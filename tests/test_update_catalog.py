import copy
import importlib.util
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('updater', ROOT/'scripts/update_catalog.py')
u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads((ROOT/'channels.json').read_text())
        self.policy = json.loads((ROOT/'policy.json').read_text())
        self.schema = json.loads((ROOT/'channels.schema.json').read_text())
        self.rule = copy.deepcopy(self.policy['channels'][0])
        self.cat = copy.deepcopy(self.catalog)
        self.cat['channels'] = [self.cat['channels'][0]]
        self.pol = copy.deepcopy(self.policy)
        self.pol['channels'] = [self.rule]
        self.url = 'https://tv-trt1.medya.trt.com.tr/new-live.m3u8'
        self.entry = {'directoryId':'TRT1.tr', 'label':'TRT 1', 'url':self.url, 'specialHeaders':False}

    @staticmethod
    def ok(url, rule):
        return {'ok':True, 'reason':'fixture'}

    @staticmethod
    def fail(url, rule):
        return {'ok':False, 'reason':'fixture_failure'}

    def merge(self, entries=None, probe=None):
        return u.update(self.cat, self.pol, entries or [], probe or self.ok, '2026-12-05T12:00:00Z')

    def test_initial_catalog_schema(self):
        u.validate_catalog(self.catalog, self.schema)
        self.assertEqual(188,len(self.catalog['channels']))
        self.assertEqual(39,sum(c['enabled'] for c in self.catalog['channels']))

    def test_approved_scope_count(self):
        self.assertEqual(39,len(self.policy['channels']))
        self.assertEqual({c['id'] for c in self.catalog['channels'] if c['enabled']}, {c['localId'] for c in self.policy['channels']})

    def test_parser_quality_suffix(self):
        rows=u.parse_m3u('#EXTM3U\n#EXTINF:-1 tvg-id="TRT1.tr@HD",TRT 1\nhttps://example.com/x.m3u8\n')
        self.assertEqual('TRT1.tr',rows[0]['directoryId'])

    def test_parser_missing_id_not_guessed(self):
        rows=u.parse_m3u('#EXTM3U\n#EXTINF:-1 tvg-id="",NOW\nhttps://example.com/a.m3u8')
        self.assertEqual('',rows[0]['directoryId'])

    def test_parser_marks_headers(self):
        rows=u.parse_m3u('#EXTM3U\n#EXTINF:-1 tvg-id="A.tr",A\n#EXTVLCOPT:http-referrer=x\nhttps://example.com/a')
        self.assertTrue(rows[0]['specialHeaders'])

    def test_parser_rejects_html(self):
        with self.assertRaises(ValueError):u.parse_m3u('<html>error</html>')

    def test_parser_limits_records(self):
        with self.assertRaises(ValueError):u.parse_m3u('#EXTM3U\n'+('#EXTINF:-1 tvg-id="A",A\nhttps://a.com/\n'*2001))

    def test_known_scoped_new_path(self):
        self.assertTrue(u.allowed_candidate(self.url,self.rule))

    def test_unknown_host(self):
        self.assertFalse(u.allowed_candidate('https://evil.example/new-live.m3u8',self.rule))

    def test_http_rejected(self):
        self.assertFalse(u.allowed_candidate(self.url.replace('https:','http:'),self.rule))

    def test_drm_dash_not_added_by_hls_auditor(self):
        self.assertFalse(u.allowed_candidate(self.url.replace('.m3u8','.mpd'),self.rule))

    def test_path_escape_rejected(self):
        for tail in ['../x.m3u8','a/../x.m3u8','%2e%2e/x.m3u8','%252e%252e/x.m3u8','a\\x.m3u8']:
            self.assertFalse(u.allowed_candidate('https://tv-trt1.medya.trt.com.tr/'+tail,self.rule))

    def test_query_secrets_rejected(self):
        for key in ['token','sid','expires','signature','session_id','secret']:
            self.assertFalse(u.allowed_candidate(self.url+'?'+key+'=anything',self.rule))

    def test_unknown_query_rejected(self):
        self.assertFalse(u.allowed_candidate(self.url+'?app=unknown',self.rule))

    def test_channel_cdn_path_scoped(self):
        r=next(r for r in self.policy['channels'] if r['name']=='Kanal D')
        self.assertTrue(u.allowed_candidate('https://demiroren.daioncdn.net/kanald/master.m3u8',r))
        self.assertFalse(u.allowed_candidate('https://demiroren.daioncdn.net/teve2/master.m3u8',r))

    def test_bloomberg_region_not_swapped(self):
        r=next(r for r in self.policy['channels'] if r['name']=='Bloomberg')
        self.assertFalse(u.allowed_candidate('https://bloomberg.com/media-manifest/streams/us.m3u8',r))
        self.assertTrue(u.allowed_candidate('https://bloomberg.com/media-manifest/streams/eu.m3u8',r))

    def test_private_urls(self):
        for url in ['https://127.0.0.1/a','https://10.0.0.1/a','https://[::1]/a','https://localhost/a','https://a.internal/a','https://user:pw@example.com/a','https://example.com:8443/a','https://example.com/a#x']:
            with self.subTest(url=url),self.assertRaises(ValueError):u.safe_url(url)

    def test_private_dns(self):
        with patch.object(socket,'getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):u.dns_addresses('example.com')

    def test_mixed_public_private_dns(self):
        values=[(2,1,6,'',('1.1.1.1',443)),(2,1,6,'',('192.168.1.1',443))]
        with patch.object(socket,'getaddrinfo',return_value=values):
            with self.assertRaises(ValueError):u.dns_addresses('example.com')

    def test_new_source_two_passes_and_version(self):
        calls=[]
        def probe(url,rule):calls.append(url);return self.ok(url,rule)
        result,report=self.merge([self.entry],probe)
        self.assertIn(self.url,result['channels'][0]['fallbackUrls'])
        self.assertEqual(2,calls.count(self.url))
        self.assertEqual(self.cat['catalogVersion']+1,result['catalogVersion'])
        self.assertEqual('updated',report['status'])
        self.assertNotIn(self.url,self.cat['channels'][0]['fallbackUrls'])

    def test_second_sample_failure_blocks_new_source(self):
        calls={}
        def probe(url,rule):
            calls[url]=calls.get(url,0)+1
            return {'ok':url!=self.url or calls[url]==1,'reason':'fixture'}
        result,_=self.merge([self.entry],probe)
        self.assertEqual(self.cat,result)

    def test_total_failure_keeps_exact_catalog(self):
        result,_=self.merge([self.entry],self.fail)
        self.assertEqual(self.cat,result)

    def test_upstream_absence_does_not_remove_channels(self):
        result,_=u.update(self.catalog,self.policy,[],self.ok)
        self.assertEqual(self.catalog,result)

    def test_unknown_identity_quarantined(self):
        self.entry['directoryId']='Different.tr'
        result,report=self.merge([self.entry])
        self.assertEqual(self.cat,result)
        self.assertEqual('unknown_identity',report['reviewCandidates'][0]['reason'])

    def test_header_source_quarantined(self):
        self.entry['specialHeaders']=True
        result,report=self.merge([self.entry])
        self.assertEqual(self.cat,result)
        self.assertEqual(1,len(report['reviewCandidates']))

    def test_existing_fallback_can_promote_without_deletion(self):
        primary=self.cat['channels'][0]['primaryUrl']
        def probe(url,rule):return {'ok':url!=primary,'reason':'fixture'}
        result,_=self.merge([],probe)
        c=result['channels'][0]
        self.assertNotEqual(primary,c['primaryUrl'])
        self.assertEqual(set([self.cat['channels'][0]['primaryUrl']]+self.cat['channels'][0]['fallbackUrls']),set([c['primaryUrl']]+c['fallbackUrls']))

    def test_new_success_can_replace_failed_primary(self):
        def probe(url,rule):return {'ok':url==self.url,'reason':'fixture'}
        result,_=self.merge([self.entry],probe)
        self.assertEqual(self.url,result['channels'][0]['primaryUrl'])
        self.assertIn(self.cat['channels'][0]['primaryUrl'],result['channels'][0]['fallbackUrls'])

    def test_mass_change_hold(self):
        self.pol['maxChangedChannelsPerRun']=0
        result,report=self.merge([self.entry])
        self.assertEqual(self.cat,result)
        self.assertEqual('mass_change_held',report['status'])
        self.assertEqual(0,report['changesApplied'])

    def test_duplicate_entries_do_not_duplicate_sources(self):
        result,_=self.merge([self.entry,self.entry])
        self.assertEqual(1,result['channels'][0]['fallbackUrls'].count(self.url))

    def test_no_timestamp_only_version_change(self):
        result,_=self.merge()
        self.assertEqual(self.cat,result)

    def test_catalog_unique_ids(self):
        self.cat['channels'].append(copy.deepcopy(self.cat['channels'][0]))
        with self.assertRaises(ValueError):u.validate_catalog(self.cat,self.schema)

    def test_disabled_channels_not_activated(self):
        result,_=u.update(self.catalog,self.policy,[self.entry],self.ok)
        self.assertEqual([(c['id'],c['enabled']) for c in self.catalog['channels']],[(c['id'],c['enabled']) for c in result['channels']])
        self.assertEqual([(c['id'],c['number'],c['name']) for c in self.catalog['channels']],[(c['id'],c['number'],c['name']) for c in result['channels']])

    def test_review_does_not_leak_full_url_query(self):
        self.entry['url']='https://unknown.example/live.m3u8?token=private-value'
        _,report=self.merge([self.entry])
        text=json.dumps(report)
        self.assertNotIn('private-value',text)
        self.assertNotIn('?token',text)

    def test_source_count_bounded(self):
        entries=[{**self.entry,'url':self.url.replace('new-live',f'new-{i}')} for i in range(20)]
        result,report=self.merge(entries)
        c=result['channels'][0]
        self.assertLessEqual(1+len(c['fallbackUrls']),self.pol['maxSourcesPerChannel'])
        self.assertLessEqual(report['probedSources'],self.pol['maxSourcesPerChannel'])

    def test_upstream_size_guard(self):
        with self.assertRaises(ValueError):u.check_upstream([],self.policy)

    def test_upstream_drop_guard(self):
        with self.assertRaises(ValueError):u.check_upstream([{}]*110,self.policy,220)
        u.check_upstream([{}]*220,self.policy,220)

    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'a.json'
            u.atomic_json(p,{'a':1})
            self.assertEqual({'a':1},json.loads(p.read_text()))
            self.assertFalse(p.with_suffix('.json.tmp').exists())

    def test_container_rejects_html(self):
        self.assertFalse(u.media_container(b'<html>'+b'x'*500))
        self.assertTrue(u.media_container(b'G'+b'x'*187+b'G'+b'x'*187))

    def hls_probe(self, mode='ok'):
        calls=[]
        def manifest(seq):
            extra='#EXT-X-KEY:METHOD=AES-128,URI="https://evil.example/key"\n' if mode=='encrypted' else ''
            end='#EXT-X-ENDLIST\n' if mode=='vod' else ''
            return ('#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:'+str(seq)+'\n'+extra+'#EXTINF:6,\nseg'+str(seq)+'.ts\n#EXTINF:6,\nseg'+str(seq+1)+'.ts\n'+end).encode()
        def fetch(url,hosts,sample=False):
            calls.append((url,sample))
            if sample:
                return ((b'G'+b'x'*187)*3 if mode!='badmedia' else b'<html>'+b'x'*500),url
            n=sum(not c[1] for c in calls)
            return manifest(1 if mode=='stale' or n==1 else 2),url
        result=u.probe_hls(self.cat['channels'][0]['primaryUrl'],self.rule,fetch,lambda _:None)
        return result,calls

    def test_probe_progress(self):
        result,_=self.hls_probe()
        self.assertTrue(result['ok'])

    def test_probe_stale_rejected(self):
        result,_=self.hls_probe('stale')
        self.assertFalse(result['ok'])
        self.assertEqual('no_live_progress',result['reason'])

    def test_probe_encryption_no_key_fetch(self):
        result,calls=self.hls_probe('encrypted')
        self.assertFalse(result['ok'])
        self.assertFalse(any('/key' in c[0] for c in calls))

    def test_probe_vod_rejected(self):
        self.assertFalse(self.hls_probe('vod')[0]['ok'])

    def test_probe_bad_media(self):
        self.assertFalse(self.hls_probe('badmedia')[0]['ok'])

    def test_unapproved_network_host_before_dns(self):
        with patch.object(u,'dns_addresses') as dns:
            with self.assertRaises(ValueError):u.get('https://evil.example/a',{'example.com'})
            dns.assert_not_called()


    def test_dns_prefers_ipv4_when_ipv6_unavailable(self):
        values=[(10,1,6,'',('2606:4700:4700::1111',443,0,0)),(2,1,6,'',('8.8.8.8',443))]
        with patch.object(socket,'getaddrinfo',return_value=values):
            self.assertEqual('8.8.8.8',u.dns_addresses('example.com')[0])

    def fake_connection(self, status=200, headers=None, body=b'abc'):
        headers=headers or {}
        class Response:
            def __init__(self):self.status=status;self.offset=0
            def getheader(self,key,default=None):return headers.get(key,default)
            def read(self,n):
                chunk=body[self.offset:self.offset+n];self.offset+=len(chunk);return chunk
        class Connection:
            def __init__(self,*a,**kw):pass
            def request(self,*a,**kw):pass
            def getresponse(self):return Response()
            def close(self):pass
        return Connection

    def test_redirect_cannot_escape_host_allowlist(self):
        cls=self.fake_connection(302,{'Location':'https://evil.example/file'})
        with patch.object(u,'dns_addresses',return_value=['8.8.8.8']),patch.object(u.http.client,'HTTPSConnection',cls):
            with self.assertRaisesRegex(ValueError,'unapproved_redirect_or_media_host'):
                u.get('https://example.com/a',{'example.com'})

    def test_declared_oversized_body_rejected(self):
        cls=self.fake_connection(200,{'Content-Length':str(u.MAX_BODY+1)})
        with patch.object(u,'dns_addresses',return_value=['8.8.8.8']),patch.object(u.http.client,'HTTPSConnection',cls):
            with self.assertRaisesRegex(ValueError,'body_limit'):u.get('https://example.com/a',{'example.com'})

    def test_streamed_oversized_body_rejected(self):
        cls=self.fake_connection(200,{},b'a'*(u.MAX_BODY+1))
        with patch.object(u,'dns_addresses',return_value=['8.8.8.8']),patch.object(u.http.client,'HTTPSConnection',cls):
            with self.assertRaisesRegex(ValueError,'body_limit'):u.get('https://example.com/a',{'example.com'})

    def test_media_read_bounded(self):
        cls=self.fake_connection(206,{},b'a'*(u.MAX_SAMPLE*2))
        with patch.object(u,'dns_addresses',return_value=['8.8.8.8']),patch.object(u.http.client,'HTTPSConnection',cls):
            body,_=u.get('https://example.com/a',{'example.com'},True)
            self.assertEqual(u.MAX_SAMPLE,len(body))

    def test_oserror_details_do_not_leak_url(self):
        def fail(*a,**k):raise OSError(101,'secret-url-token')
        result=u.probe_hls(self.cat['channels'][0]['primaryUrl'],self.rule,fail,lambda _:None)
        self.assertIn('errno101',result['reason'])
        self.assertNotIn('secret-url-token',result['reason'])


    def test_reviewed_six_channel_expansion(self):
        names={'TV4','Ekotürk','Powerturk TV','Cine 1','Kanal 15','France 24 English'}
        rows=[c for c in self.catalog['channels'] if c['name'] in names]
        self.assertEqual(6,len(rows))
        self.assertTrue(all(c['enabled'] and c['status']=='verified' for c in rows))

    def test_cine1_scope_not_entire_memfs_directory(self):
        r=next(r for r in self.policy['channels'] if r['name']=='Cine 1')
        self.assertTrue(u.allowed_candidate(r['approvedUrls'][0],r))
        self.assertFalse(u.allowed_candidate('https://canliyayin.cine1.com.tr/memfs/other-channel.m3u8',r))

    def test_france24_english_not_french(self):
        r=next(r for r in self.policy['channels'] if r['name']=='France 24 English')
        for url in r['approvedUrls']:
            self.assertTrue(u.allowed_candidate(url,r))
            self.assertFalse(u.allowed_candidate(url.replace('F24_EN','F24_FR'),r))

    def test_powerturk_not_other_power_channels(self):
        r=next(r for r in self.policy['channels'] if r['name']=='Powerturk TV')
        self.assertFalse(u.allowed_candidate(r['approvedUrls'][0].replace('/powerturkTV/','/powerTV/'),r))

    def test_new_scopes_reject_auth_query(self):
        for r in self.policy['channels'][-6:]:
            self.assertTrue(all(u.allowed_candidate(url,r) for url in r['approvedUrls']))
            self.assertFalse(u.allowed_candidate(r['approvedUrls'][0]+'?token=example',r))

    def test_passive_channels_still_never_auto_enabled(self):
        result,report=u.update(self.catalog,self.policy,[],self.ok,'2026-12-05T22:00:00Z')
        self.assertEqual(149,sum(not c['enabled'] for c in result['channels']))
        self.assertEqual([(c['id'],c['enabled']) for c in self.catalog['channels']],[(c['id'],c['enabled']) for c in result['channels']])


if __name__=='__main__':
    unittest.main()
