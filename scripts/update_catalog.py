#!/usr/bin/env python3
"""Conservative scheduled catalogue maintenance; untrusted M3U never executes code.
No user login, DRM keys, proxy bypass or TLS bypass. Unknown identities/origins are
reported, never activated. No destructive channel deletion on transient failures.
"""
from __future__ import annotations
import argparse, concurrent.futures, copy, datetime as dt, hashlib, http.client
import ipaddress, json, os, re, socket, ssl, time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
import jsonschema
import m3u8

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 2 * 1024 * 1024
MAX_SAMPLE = 128 * 1024
MAX_URL = 4096
MAX_REQUESTS_PER_PROBE = 9
UA = 'CalisTV-CatalogAudit/1.0'
SENSITIVE = re.compile(r'(token|secret|password|authorization|signature|expires|session|^sid$|^key$)', re.I)


def utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00', 'Z')


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()[:20]


def safe_url(url):
    if not isinstance(url, str) or len(url) > MAX_URL or any(ord(c) < 33 for c in url):
        raise ValueError('invalid_url')
    p = urlsplit(url)
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.port not in (None, 443) or p.fragment:
        raise ValueError('https_public_only')
    if p.hostname.endswith(('.local', '.internal', '.localhost')) or p.hostname in ('localhost', 'metadata.google.internal'):
        raise ValueError('private_host')
    try:
        if not ipaddress.ip_address(p.hostname).is_global:
            raise ValueError('private_ip')
    except ValueError as e:
        if str(e) == 'private_ip':
            raise
    return p


def dns_addresses(host):
    addresses = sorted({r[4][0] for r in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)},
                       key=lambda a: (ipaddress.ip_address(a).version, a))
    if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise ValueError('private_dns_rejected')
    return addresses


def get(url, allowed_hosts, sample=False):
    """Bounded GET, explicit per-hop host checks. Connect to validated IP with original TLS SNI.
    DNS pinning avoids a second resolver lookup between validation and connect.
    No cookies, environment proxies, auth or browser headers are used.
    """
    deadline = time.monotonic() + 25
    current = url
    for hop in range(4):
        p = safe_url(current)
        if p.hostname not in allowed_hosts:
            raise ValueError('unapproved_redirect_or_media_host')
        addresses = dns_addresses(p.hostname)
        c = http.client.HTTPSConnection(p.hostname, 443, timeout=8, context=ssl.create_default_context())
        # HTTPSConnection wraps this socket with server_hostname=self.host.
        def pinned_connection(address, timeout=8, source_address=None, **_):
            last = None
            for ip in addresses[:2]:
                try:
                    return socket.create_connection((ip, 443), min(timeout, max(0.1, deadline-time.monotonic())), source_address)
                except OSError as exc:
                    last = exc
            raise last or OSError('connect_failed')
        c._create_connection = pinned_connection
        try:
            path = p.path or '/'
            if p.query:
                path += '?' + p.query
            headers = {'User-Agent': UA, 'Accept': '*/*', 'Accept-Encoding': 'identity'}
            if sample:
                headers['Range'] = 'bytes=0-131071'
            c.request('GET', path, headers=headers)
            response = c.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                if hop == 3 or not response.getheader('Location'):
                    raise ValueError('redirect_limit')
                current = urljoin(current, response.getheader('Location'))
                continue
            if response.status not in ((200, 206) if sample else (200,)):
                raise ValueError('http_' + str(response.status))
            if response.getheader('Content-Encoding', 'identity').lower() not in ('identity', ''):
                raise ValueError('unexpected_content_encoding')
            limit = MAX_SAMPLE if sample else MAX_BODY
            if not sample and int(response.getheader('Content-Length', '0')) > limit:
                raise ValueError('body_limit')
            data = bytearray()
            while len(data) <= limit:
                if time.monotonic() > deadline:
                    raise ValueError('request_deadline')
                chunk = response.read(min(32768, limit + (0 if sample else 1) - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if sample and len(data) >= limit:
                    break
            if len(data) > limit:
                raise ValueError('body_limit')
            return bytes(data), current
        finally:
            c.close()
    raise ValueError('redirect_limit')


def parse_m3u(text):
    if not text.lstrip('\ufeff \t\r\n').startswith('#EXTM3U'):
        raise ValueError('not_m3u')
    pending = None
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('#EXTINF:'):
            attrs = dict(re.findall(r'([\w-]+)="([^"\r\n]*)"', line))
            pending = {'directoryId': attrs.get('tvg-id', '').split('@')[0],
                       'label': line.split(',', 1)[1][:200] if ',' in line else '', 'specialHeaders': False}
        elif pending and line.startswith(('#EXTVLCOPT:', '#KODIPROP:', '#EXTHTTP:')):
            pending['specialHeaders'] = True
        elif pending and line and not line.startswith('#'):
            pending['url'] = line
            out.append(pending)
            pending = None
            if len(out) > 2000:
                raise ValueError('too_many_entries')
    return out


def allowed_candidate(url, rule):
    """A pre-reviewed channel scope, never a global CDN wildcard.
    Path traversal and ephemeral query secrets are rejected. Fixed public query values
    are allowed only when explicitly recorded in the reviewed channel rule.
    """
    try:
        p = safe_url(url)
        if p.path.lower().endswith('.mpd'):
            return False  # preserved existing DASH can stay; this auditor does not verify it
        path = unquote(unquote(p.path))
        if path != p.path or '\\' in path or any(x in ('.', '..') for x in path.split('/')):
            return False
        query = parse_qs(p.query, keep_blank_values=True, strict_parsing=True) if p.query else {}
        if any(SENSITIVE.search(k) for k in query):
            return False
        for r in rule['manifestRules']:
            if 'https://' + p.netloc != r['origin']:
                continue
            if r['exactPathOnly']:
                if path != r['approvedPath']:
                    continue
            elif not (path.startswith(r['pathPrefix']) and path.lower().endswith('.m3u8')):
                continue
            values = r['queryValues']
            if all(k in values and len(v) == 1 and v[0] in values[k] for k, v in query.items()):
                return True
    except (ValueError, KeyError, TypeError):
        return False
    return False


def media_container(data):
    if len(data) < 376:
        return False
    ts = any(data[i] == 0x47 and data[i+188] == 0x47 for i in range(min(188, len(data)-188)))
    return ts or any(box in data[:512] for box in (b'moof', b'styp', b'ftyp'))


def probe_hls(url, rule, fetch=get, sleeper=time.sleep):
    """One technical sample: live HLS -> rendition -> init/media -> progress.
    No decryption keys are fetched. Separate audio tracks and decode are not proven.
    """
    hosts = set(rule['mediaHosts'])
    calls = 0
    def read(u, sample=False):
        nonlocal calls
        calls += 1
        if calls > MAX_REQUESTS_PER_PROBE:
            raise ValueError('probe_request_limit')
        return fetch(u, hosts, sample)
    def playlist(u):
        data, final = read(u)
        text = data.decode('utf-8-sig')
        if not text.strip().startswith('#EXTM3U'):
            raise ValueError('not_hls')
        return m3u8.loads(text, uri=final), final
    try:
        pl, base = playlist(url)
        if pl.is_variant:
            variants = [p for p in pl.playlists if not p.stream_info.resolution or p.stream_info.resolution[1] <= 1080]
            if not variants:
                raise ValueError('no_supported_variant')
            variant = min(variants, key=lambda p: abs((p.stream_info.bandwidth or 1500000)-1500000))
            pl, base = playlist(variant.absolute_uri)
        if pl.is_variant or not pl.segments or pl.is_endlist or pl.playlist_type == 'VOD':
            raise ValueError('not_live_media')
        if not pl.target_duration or not (0 < pl.target_duration <= 30) or any(not s.duration or s.duration <= 0 for s in pl.segments):
            raise ValueError('invalid_duration')
        if any(k and k.method not in (None, 'NONE') for k in pl.keys):
            raise ValueError('encrypted_not_audited')
        s = pl.segments[-2] if len(pl.segments) > 1 else pl.segments[-1]
        if s.init_section:
            data, _ = read(urljoin(base, s.init_section.uri), True)
            if not any(box in data[:512] for box in (b'ftyp', b'moov')):
                raise ValueError('invalid_init')
        data, _ = read(s.absolute_uri, True)
        if not media_container(data):
            raise ValueError('invalid_segment')
        first = (pl.media_sequence, tuple(s.absolute_uri for s in pl.segments))
        sleeper(min(31, max(5, pl.target_duration * 1.3)))
        nxt, _ = playlist(base)
        if nxt.is_endlist or nxt.is_variant or not nxt.segments:
            raise ValueError('invalid_recheck')
        if any(k and k.method not in (None, 'NONE') for k in nxt.keys):
            raise ValueError('encrypted_recheck')
        second = (nxt.media_sequence, tuple(s.absolute_uri for s in nxt.segments))
        if second == first or nxt.media_sequence < pl.media_sequence:
            raise ValueError('no_live_progress')
        return {'ok': True, 'reason': 'live_manifest_media_progress'}
    except Exception as exc:
        # Never print response bodies, full URLs or exception strings with remote tokens.
        known = str(exc) if isinstance(exc, ValueError) and re.fullmatch('[a-z0-9_]+', str(exc)) else type(exc).__name__
        if isinstance(exc, OSError) and exc.errno is not None:
            known += '_errno' + str(exc.errno)
        return {'ok': False, 'reason': known[:80]}


def validate_catalog(cat, schema):
    jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(cat)
    channels = cat['channels']
    if len({c['id'] for c in channels}) != len(channels) or len({c['number'] for c in channels}) != len(channels):
        raise ValueError('duplicate_identity_or_number')
    if not any(c['enabled'] for c in channels):
        raise ValueError('no_active_channels')
    for c in channels:
        urls = ([c['primaryUrl']] if c['primaryUrl'] else []) + c['fallbackUrls']
        if len(set(urls)) != len(urls):
            raise ValueError('duplicate_source')
        for u in urls:
            safe_url(u)


def fingerprint(cat):
    value = copy.deepcopy(cat)
    value.pop('catalogVersion', None)
    value.pop('generatedAt', None)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def update(cat, policy, entries, audit, stamp=None):
    """Pure merge with injected audit. It never removes channels or old sources.
    A working fallback may become primary after a failed primary. Unknown paths,
    identities and hosts cannot mutate the allowlist or channel metadata.
    """
    stamp = stamp or utcnow()
    new = copy.deepcopy(cat)
    known = {r['directoryId']: r for r in policy['channels'] if r['directoryId']}
    by_id = {r['localId']: r for r in policy['channels']}
    grouped = {}
    review = []
    for entry in entries:
        rule = known.get(entry['directoryId'])
        if not rule or entry['specialHeaders'] or not allowed_candidate(entry['url'], rule):
            try:
                host = (urlsplit(entry['url']).hostname or '')[:253]
            except ValueError:
                host = ''
            review.append({'directoryId': entry['directoryId'][:160], 'name': entry['label'][:160],
                           'sourceHash': digest(entry['url']), 'host': host,
                           'reason': 'unknown_identity' if not rule else 'outside_reviewed_scope_or_headers'})
            continue
        grouped.setdefault(rule['localId'], []).append(entry['url'])
    jobs = []
    new_count = 0
    for c in cat['channels']:
        rule = by_id.get(c['id'])
        if not rule or not c['enabled']:
            continue
        old = [c['primaryUrl']] + c['fallbackUrls']
        candidates = list(dict.fromkeys(old + sorted(set(grouped.get(c['id'], [])))))
        selected = []
        for u in candidates:
            if not allowed_candidate(u, rule):
                continue
            if u not in old:
                if new_count >= policy['maxNewSourcesPerRun'] or len(selected) >= policy['maxSourcesPerChannel']:
                    continue
                new_count += 1
            selected.append(u)
        jobs.extend((c['id'], u, rule, u in old) for u in selected)
    outcomes = {}
    def run(job):
        cid, u, rule, existed = job
        a = audit(u, rule)
        # Two separate complete samples before any new publication/promotion.
        b = audit(u, rule) if a['ok'] else {'ok': False, 'reason': 'first_sample_failed'}
        return cid, u, {'ok': bool(a['ok'] and b['ok']), 'samples': [a, b], 'existing': existed}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for cid, u, outcome in pool.map(run, jobs):
            outcomes[cid, u] = outcome
    changes = []
    for c in new['channels']:
        if c['id'] not in by_id or not c['enabled']:
            continue
        old = [c['primaryUrl']] + c['fallbackUrls']
        passed = [u for (cid, u), result in outcomes.items() if cid == c['id'] and result['ok']]
        additions = [u for u in passed if u not in old]
        if len(old) >= policy['maxSourcesPerChannel']:
            additions = []
        else:
            additions = additions[:policy['maxSourcesPerChannel']-len(old)]
        sources = old + additions
        old_primary = outcomes.get((c['id'], c['primaryUrl']))
        if old_primary and not old_primary['ok'] and passed:
            replacement = next((u for u in passed if u in sources and u != c['primaryUrl']), None)
            if replacement:
                sources = [replacement] + [u for u in sources if u != replacement]
        if sources == old:
            continue
        c['primaryUrl'], c['fallbackUrls'] = sources[0], sources[1:]
        c['verifiedAt'] = stamp
        for u in additions:
            rule = by_id[c['id']]
            c['sourceEvidence'].append({'url': u, 'pageUrl': rule['evidencePages'][0],
                'basis': 'reviewed_channel_scope_and_two_live_hls_samples', 'protocol': 'hls',
                'testId': digest(c['id'] + u + stamp),
                'note': 'Evidence page is inherited scope provenance, not a claim that this exact URL was re-extracted from that page.'})
        changes.append({'localId': c['id'], 'number': c['number'], 'name': c['name'],
                        'addedSources': len(additions), 'primaryChanged': sources[0] != old[0]})
    if len(changes) > policy['maxChangedChannelsPerRun']:
        new = copy.deepcopy(cat)
        hold = 'mass_change_held'
    else:
        hold = None
        if fingerprint(new) != fingerprint(cat):
            # +1 only after a real semantic change, never timestamp-only publication.
            new['catalogVersion'] = cat['catalogVersion'] + 1
            new['generatedAt'] = stamp
    report = {'checkedAt': stamp, 'status': hold or ('updated' if fingerprint(new) != fingerprint(cat) else 'kept_last_good'),
              'upstreamEntries': len(entries), 'probedSources': len(outcomes),
              'passedTwoSamples': sum(x['ok'] for x in outcomes.values()),
              'changes': changes, 'changesApplied': 0 if hold else len(changes),
              'reviewCandidates': review,
              'checks': [{'localId': cid, 'sourceHash': digest(u), **value} for (cid, u), value in outcomes.items()],
              'limits': ['Short HTTP/HLS/media/progress samples; not decoder, audio-track or long-duration device proof.',
                         'Existing failed or upstream-absent channels are retained, not declared freshly verified.',
                         'Unknown channel identities, origins, paths outside scope, and headers require review.',
                         'Geographic restrictions on GitHub runners can produce false negatives.']}
    return new, report


def check_upstream(entries, policy, previous_count=None):
    count = len(entries)
    if not policy['minUpstreamEntries'] <= count <= policy['maxUpstreamEntries']:
        raise ValueError('upstream_size_guard')
    if previous_count and count < previous_count * (1-policy['maxUpstreamDropFraction']):
        raise ValueError('upstream_mass_drop_guard')


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+'.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sample-channels', type=int, default=0, help='Probe first N approved channels; NEVER publishes a catalogue or status')
    args = ap.parse_args()
    if args.sample_channels < 0:
        ap.error('sample-channels must be nonnegative')
    last_report = ROOT/'reports/last_run.json'
    try:
        cat = json.loads((ROOT/'channels.json').read_text())
        schema = json.loads((ROOT/'channels.schema.json').read_text())
        policy = json.loads((ROOT/'policy.json').read_text())
        validate_catalog(cat, schema)
        body, _ = get(policy['upstream'], {'raw.githubusercontent.com'})
        entries = parse_m3u(body.decode('utf-8-sig'))
        status_path = ROOT/'reports/status.json'
        before = json.loads(status_path.read_text()) if status_path.exists() else {}
        check_upstream(entries, policy, before.get('lastAcceptedUpstreamEntries', policy.get('referenceEntryCount')))
        if args.sample_channels:
            policy['channels'] = policy['channels'][:args.sample_channels]
        updated, report = update(cat, policy, entries, probe_hls)
        validate_catalog(updated, schema)
        if [(c['id'],c['number'],c['name'],c['category'],c['enabled']) for c in updated['channels']] != [(c['id'],c['number'],c['name'],c['category'],c['enabled']) for c in cat['channels']]:
            raise ValueError('identity_or_activation_changed')
        if args.sample_channels:
            report['status'] = 'sample_only_no_publication'
            report['changesApplied'] = 0
        atomic_json(last_report, report)
        if report['status'] == 'mass_change_held':
            raise ValueError('mass_change_held')
        if not args.sample_channels:
            if updated != cat:
                # Git history archives catalogue versions; no ever-growing archive directory.
                atomic_json(ROOT/'channels.json', updated)
            summary = {k: report[k] for k in ('checkedAt','status','upstreamEntries','probedSources','passedTwoSamples','changesApplied')}
            summary['lastAcceptedUpstreamEntries'] = len(entries)
            summary['catalogVersion'] = updated['catalogVersion']
            atomic_json(status_path, summary)
        print(json.dumps({k:report[k] for k in ('status','upstreamEntries','probedSources','passedTwoSamples','changesApplied')}))
    except Exception as exc:
        # Fail closed: no partial writes are committed by the workflow on failure.
        previous = json.loads(last_report.read_text()) if last_report.exists() else {}
        previous.update({'failedAt':utcnow(), 'status':'failed_kept_last_good',
                         'error': str(exc) if isinstance(exc, ValueError) and re.fullmatch('[a-z0-9_]+',str(exc)) else type(exc).__name__})
        atomic_json(last_report, previous)
        print('Catalogue maintenance failed; last-good catalogue must remain unchanged.')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
