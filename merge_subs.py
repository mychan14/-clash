#!/usr/bin/env python3
"""免费源 + 本机自有订阅 -> 真代理测试 -> 合并去重 -> 生成单条订阅 YAML。
仅依赖 Python 标准库、curl、node(带 yaml 包) 和 mihomo 内核。
"""
import base64, concurrent.futures, json, os, re, subprocess, sys, time, urllib.parse, urllib.request, sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
CORE = os.environ.get('MIHOMO_CORE') or os.path.join(
    BASE, 'mihomo-windows-amd64-compatible.exe' if os.name == 'nt' else 'mihomo-linux-amd64-compatible')
NODE_HELPER = os.path.join(BASE, 'dump_yaml.js')
YAML_DUMPER = os.path.join(BASE, 'stringify_yaml.js')
TEMPLATE_REPO = 'https://github.com/Accademia/Clash_Configuration_Template'
TEMPLATE_URLS = [
    'https://raw.githubusercontent.com/Accademia/Clash_Configuration_Template/main/%5BMobile%5D-WhiteList-03-Non.AntiAD.yaml',
    'https://cdn.jsdelivr.net/gh/Accademia/Clash_Configuration_Template/%5BMobile%5D-WhiteList-03-Non.AntiAD.yaml',
]
OUT = os.path.join(BASE, 'sub.yaml')
REPORT = os.path.join(BASE, 'report.json')
# 公开免费源（云端实时抓取，主备链切换）
PUBLIC_SOURCES = [
    ('lemon_clash.yaml', [
        'https://raw.githubusercontent.com/lemonnova/free-clash-nodes/main/clash.yaml',
        'https://lemonnova.github.io/free-clash-nodes/clash.yaml',
    ]),
    ('pawdroid_sub.txt', [
        'https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub',
    ]),
    ('ruoshii_clash.yaml', [
        'https://raw.githubusercontent.com/ruoshii/free-node-pool/main/dist/clash.yaml',
    ]),
    ('ruoshii_v2ray.txt', [
        'https://raw.githubusercontent.com/ruoshii/free-node-pool/main/dist/v2ray.txt',
    ]),
]
CANDIDATE_CAP = 1400
TEST_TIMEOUT_MS = 8000
CONCURRENCY = 64
MAX_KEEP = 80
API_PORT = 19090
MIXED_PORT = 17890
# 用真实业务目标校验，避免只通 gstatic/generate_204 的"测速专用"假节点混入
TEST_URL = 'https://www.youtube.com'
TEST_EXPECTED = 200
VERIFY_URL = 'https://www.google.com'
VERIFY_EXPECTED = 200
# 线上定时更新的公开精选源（实时抓取，不落盘，随每日任务自动保鲜）
EXTRA_SOURCES = [
    ('hulibuld', [
        'https://raw.githubusercontent.com/hulibuld/free-nodes-daily/main/output/clash.yaml',
        'https://cdn.jsdelivr.net/gh/hulibuld/free-nodes-daily@main/output/clash.yaml',
    ]),
    ('freeharbor', [
        'https://raw.githubusercontent.com/Leechuihui/FreeHarbor/main/clients/clash.yaml',
        'https://cdn.jsdelivr.net/gh/Leechuihui/FreeHarbor@main/clients/clash.yaml',
    ]),
    ('freeharbor-verified', [
        'https://blog.bgcbuilding.com/freeharbor/sub/verified.txt',
        'https://raw.githubusercontent.com/Leechuihui/FreeHarbor/main/sub/verified.txt',
    ]),
    ('nodepool', [
        'https://cdn.jsdelivr.net/gh/Jessie-guan/node-pool@main/dist/clash.yaml',
        'https://raw.githubusercontent.com/Jessie-guan/node-pool/main/dist/clash.yaml',
    ]),
]
PRIORITY_TAGS = ('free[hulibuld]', 'free[freeharbor-verified]', 'free[nodepool]')

def is_priority(tag):
    return tag.startswith(('own', 'lemon', 'pawdroid')) or tag in PRIORITY_TAGS

def curl(url, timeout=25, headers=None):
    cmd = ['curl', '-sL', '--compressed', '-m', str(timeout)]
    if headers:
        for h in headers: cmd += ['-H', h]
    return subprocess.run(cmd + [url], capture_output=True).stdout

def yaml_json(path):
    p = subprocess.run(['node', NODE_HELPER, path], capture_output=True)
    try: return json.loads(p.stdout or b'{}')
    except Exception: return {}

def yaml_dump(obj, path):
    """把 dict 序列化为 YAML 文件（保留中文与完整规则结构）。"""
    tmp = path + '.json'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)
    p = subprocess.run(['node', YAML_DUMPER, tmp], capture_output=True)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError('YAML 序列化失败: ' + (p.stderr or b'').decode('utf-8', 'replace')[:300])
    with open(path, 'wb') as f:
        f.write(p.stdout)
    os.remove(tmp)

def b64d(s):
    s = s.strip().replace('-', '+').replace('_', '/')
    s += '=' * ((4 - len(s) % 4) % 4)
    try: return base64.b64decode(s).decode('utf-8', 'replace')
    except Exception: return ''

def clean_name(p, default='node'):
    n = str(p.get('name') or '').strip()
    for bad in ['\r', '\n', '\t']: n = n.replace(bad, ' ')
    return (n[:60] or default).strip()

def parse_share(line, tag='free'):
    """解析 ss/vmess/vless/trojan/hysteria2/tuic 分享链接 -> mihomo proxy dict"""
    line = line.strip()
    if not line or line.startswith('#'): return None
    if '://' not in line: return None
    scheme, rest = line.split('://', 1)
    frag = ''
    if '#' in rest:
        rest, frag = rest.rsplit('#', 1)
        frag = urllib.parse.unquote(frag)
    try:
        if scheme == 'vmess':
            d = json.loads(b64d(rest))
            p = {'name': frag or d.get('ps') or 'vmess', 'type': 'vmess',
                 'server': d.get('add'), 'port': int(d.get('port') or d.get('server_port') or 0),
                 'uuid': d.get('id'), 'alterId': int(d.get('aid') or d.get('alterId') or 0),
                 'cipher': d.get('scy') or 'auto', 'udp': True}
            net = (d.get('net') or 'tcp').lower()
            p['network'] = net if net in ('ws','grpc','h2','http','http2','tcp') else 'tcp'
            tls = str(d.get('tls') or '').lower() in ('1','true','tls')
            if tls: p['tls'] = True
            if d.get('sni') or d.get('host'): p['servername'] = d.get('sni') or d.get('host')
            if p['network'] == 'ws':
                p['ws-opts'] = {'path': d.get('path') or '/', 'headers': {'Host': d.get('host') or ''}}
            elif p['network'] == 'grpc': p['grpc-opts'] = {'grpc-service-name': d.get('path') or ''}
            elif p['network'] in ('h2','http','http2'):
                p['network'] = 'h2'; p['h2-opts'] = {'host': [d.get('host')] if d.get('host') else [], 'path': d.get('path') or '/'}
            if tls: p['skip-cert-verify'] = True
            if d.get('fp'): p['client-fingerprint'] = d['fp']
            return p if p['server'] and p['port'] else None
        if scheme == 'ss':
            u = urllib.parse.urlsplit('ss://' + rest)
            if '@' in (u.netloc or ''):
                userinfo, hostport = u.netloc.rsplit('@', 1)
                if ':' not in userinfo: userinfo = b64d(userinfo)
                method, pwd = userinfo.split(':', 1)
            else:
                dec = b64d(u.netloc)
                if '@' not in dec: return None
                methodpwd, hostport = dec.rsplit('@', 1)
                method, pwd = methodpwd.split(':', 1)
            host, port = hostport.rsplit(':', 1)
            p = {'name': frag or ('ss-' + host), 'type': 'ss', 'server': host, 'port': int(port),
                 'cipher': method, 'password': urllib.parse.unquote(pwd), 'udp': True}
            q = urllib.parse.parse_qs(u.query)
            if 'plugin' in q:
                pl = q['plugin'][0]
                if 'obfs' in pl: p['plugin'] = 'obfs'; p['plugin-opts'] = {'mode': 'http', 'host': ''}
            return p
        u = urllib.parse.urlsplit(scheme + '://' + rest)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        host, port = (u.hostname or ''), int(u.port or 0)
        if not host or not port: return None
        common = {'name': frag or (scheme + '-' + host), 'server': host, 'port': port}
        if scheme == 'trojan':
            p = dict(common, type='trojan', password=urllib.parse.unquote(u.username or ''),
                     udp=True, skip_cert_verify=True)
            if q.get('sni'): p['sni'] = q['sni']
            if q.get('type') in ('ws','grpc','h2','http'):
                net = q['type']; p['network'] = 'h2' if net == 'http' else net
                if net == 'ws': p['ws-opts'] = {'path': q.get('path') or '/', 'headers': {'Host': q.get('host') or ''}}
                elif net == 'grpc': p['grpc-opts'] = {'grpc-service-name': (q.get('path') or q.get('serviceName') or '').lstrip('/')}
                else: p['h2-opts'] = {'host': [q.get('host')] if q.get('host') else [], 'path': q.get('path') or '/'}
            if q.get('security') == 'tls': p['tls'] = True
            return p
        if scheme == 'vless':
            p = dict(common, type='vless', uuid=u.username or '', udp=True,
                     cipher='auto', tls=str(q.get('security') or '').lower() != 'none')
            p['skip-cert-verify'] = True
            if q.get('sni'): p['servername'] = q['sni']
            if q.get('fp'): p['client-fingerprint'] = q['fp']
            if q.get('security') == 'reality':
                p['reality-opts'] = {'public-key': q.get('pbk', ''), 'short-id': q.get('sid', '')}
                p['tls'] = True
            net = q.get('type') or 'tcp'
            if net == 'ws': p['network'] = 'ws'; p['ws-opts'] = {'path': q.get('path') or '/', 'headers': {'Host': q.get('host') or ''}}
            elif net == 'grpc': p['network'] = 'grpc'; p['grpc-opts'] = {'grpc-service-name': (q.get('serviceName') or q.get('path') or '').lstrip('/')}
            elif net in ('h2','http'): p['network'] = 'h2'; p['h2-opts'] = {'host': [q.get('host')] if q.get('host') else [], 'path': q.get('path') or '/'}
            return p
        if scheme in ('hysteria2', 'hy2'):
            p = dict(common, type='hysteria2', password=urllib.parse.unquote(u.username or ''),
                     skip_cert_verify=True)
            if q.get('sni'): p['sni'] = q['sni']
            if q.get('insecure'): p['skip-cert-verify'] = True
            return p
        if scheme == 'tuic':
            creds = (u.username or '').split(':', 1)
            p = dict(common, type='tuic', uuid=creds[0], password=creds[1] if len(creds) > 1 else '',
                     skip_cert_verify=True, udp=True)
            if q.get('sni'): p['sni'] = q['sni']
            if q.get('alpn'): p['alpn'] = q['alpn'].split(',')
            return p
    except Exception:
        return None
    return None

def proxies_from_text(text, tag):
    """返回 (list[dict], 说明)。自动识别 JSON/YAML clash 配置 与 base64 分享订阅。"""
    out = []
    t = text.lstrip()
    if t.startswith('{') or t.startswith('['):
        try:
            d = json.loads(t)
            if isinstance(d, dict): out = [x for x in (d.get('proxies') or []) if isinstance(x, dict)]
            elif isinstance(d, list): out = [x for x in d if isinstance(x, dict) and x.get('type')]
            return out, 'json-config'
        except Exception: pass
    if re.search(r'^\s*proxies\s*:', t, re.M):
        p = os.path.join(BASE, '_tmp_yaml.yml')
        open(p, 'w', encoding='utf-8').write(text)
        d = yaml_json(p)
        out = [x for x in (d.get('proxies') or []) if isinstance(x, dict) and x.get('type')]
        return out, 'yaml-config'
    # base64 订阅（整段）
    if not t.startswith(('vmess://','vless://','ss://','trojan://','hysteria2://','tuic://')):
        dec = b64d(t[:200000])
        if dec and '://' in dec: t = dec
    for line in t.splitlines():
        p = parse_share(line, tag)
        if p: out.append(p)
    return out, 'share-sub'

def collect():
    sources = []  # (tag, text)
    def add_file(tag, path):
        try:
            s = open(path, 'rb').read().decode('utf-8', 'replace')
            if len(s) > 20: sources.append((tag, s))
            return len(s)
        except Exception as e:
            print('  !', tag, e); return 0
    # 1) 自有订阅（GitHub Actions Secret: OWN_SUB_URLS / MINE）
    #    支持同一 Secret 内混排：http(s) 订阅 URL、分享链接、以及整段 YAML/base64 订阅内容
    raw_own = os.environ.get('OWN_SUB_URLS', '').lstrip('\ufeff').strip()
    schemes = ('http://', 'https://', 'vmess://', 'vless://', 'ss://', 'trojan://',
               'hysteria2://', 'hy2://', 'tuic://')
    own_urls, inline_lines = [], []
    for line in raw_own.splitlines():
        s = line.strip()
        if not s: continue
        if s.startswith(schemes):
            for tok in re.split(r'[\s,;]+', s):
                tok = tok.strip(' "\'`\r\n')
                if tok.startswith(schemes): own_urls.append(tok)
        else:
            inline_lines.append(line)
    http_urls = [u for u in own_urls if u.startswith(('http://', 'https://'))]
    inline_shares = [u for u in own_urls if not u.startswith(('http://', 'https://'))]
    print('自有订阅 URL:', len(http_urls), '内联节点:', len(inline_shares) + (1 if inline_lines else 0))
    for u in http_urls:
        host = urllib.parse.urlsplit(u).netloc
        # 跳过模板仓库与自建订阅回环，避免自吞上一版配置
        if ('githubusercontent.com' in host and 'Accademia' in u) or \
           ('mychan14/-clash' in u) or ('merged-clash-subscription.app.workbuddy.host' in host):
            print('  = 跳过回环/模板自有链接', host)
            continue
        b = curl(u, 25)
        if len(b) > 60:
            sources.append((f'own[{host}]', b.decode('utf-8', 'replace')))
            print('  + 抓取自有订阅', host, len(b))
        else:
            print('  - 自有订阅不可达', host)
    inline_text = '\n'.join(inline_lines + inline_shares)
    if inline_text.strip():
        sources.append(('own[inline-sub]', inline_text))
        print('  + 载入自有内联节点', len(inline_text), 'bytes')
    # 2) 公开免费源（实时现抓，主备链自动切换）
    for fn, urls in PUBLIC_SOURCES:
        for u in urls:
            b = curl(u, 30)
            if len(b) > 60:
                sources.append(('free[' + fn + ']', b.decode('utf-8', 'replace')))
                print('  + 抓取公开源', fn, len(b))
                break
        else:
            print('  - 公开源不可达', fn)
    # 3) 线上精选源（每日现抓，主备链自动切换）
    for tag, urls in EXTRA_SOURCES:
        for u in urls:
            b = curl(u, 25)
            if len(b) > 60:
                sources.append(('free[' + tag + ']', b.decode('utf-8', 'replace')))
                print('  + 抓取线上源', tag, urllib.parse.urlsplit(u).netloc, len(b))
                break
        else:
            print('  - 线上源不可达', tag)
    return sources

def normalize(p):
    """返回 (规范化 proxy, 去重键)，不合格返回 (None, None)"""
    if not isinstance(p, dict) or not p.get('server') or not p.get('port'): return None, None
    typ = str(p.get('type') or '').lower()
    if typ in ('direct','reject','selector','url-test','fallback','load-balance','relay','compatible','pass'): return None, None
    p = dict(p); p['type'] = typ
    try: p['port'] = int(p['port'])
    except Exception: return None, None
    key = (typ, str(p['server']).strip().lower(), p['port'],
           str(p.get('password') or p.get('uuid') or '').strip())
    p['name'] = clean_name(p)
    return p, key

def dedupe(proxies):
    seen, out = set(), []
    for p in proxies:
        p, key = normalize(p)
        if p and key not in seen:
            seen.add(key); out.append(p)
    return out

def unique_names(items):
    seen, out = set(), []
    for i, p in enumerate(items):
        n = p['name']
        if n in seen:
            k = 2
            while f'{n} #{k}' in seen: k += 1
            n = f'{n} #{k}'
        seen.add(n); p = dict(p); p['name'] = n; out.append(p)
    return out

def build_test_config(items, path):
    lines = ['mixed-port: %d' % MIXED_PORT, 'allow-lan: false', 'mode: direct',
             'log-level: error', 'external-controller: 127.0.0.1:%d' % API_PORT,
             'ipv6: false', 'proxies:']
    for p in items: lines.append('- ' + json.dumps(p, ensure_ascii=False))
    open(path, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')

def api_get(path, timeout=8):
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d%s' % (API_PORT, path), timeout=timeout) as r:
            return json.loads(r.read())
    except Exception: return None

def test_one(item, url=TEST_URL, expected=TEST_EXPECTED, timeout=TEST_TIMEOUT_MS):
    name = item['name']
    q = urllib.parse.quote(name, safe='')
    r = api_get('/proxies/%s/delay?timeout=%d&url=%s&expected=%d' % (
        q, timeout, urllib.parse.quote(url, safe=''), expected), timeout / 1000 + 4)
    if isinstance(r, dict) and isinstance(r.get('delay'), int) and r['delay'] >= 0:
        return name, r['delay']
    return name, None

def test_all(items):
    cfg = os.path.join(BASE, '_test_config.yaml')
    build_test_config(items, cfg)
    proc = subprocess.Popen([CORE, '-d', BASE, '-f', cfg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        if api_get('/version'): break
        time.sleep(0.5)
    else:
        proc.terminate(); print('内核启动失败'); return {}
    print('内核已启动, 开始测试', len(items), '个节点...')
    results = {}
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
        futs = {ex.submit(test_one, p): p for p in items}
        done = 0
        for f in concurrent.futures.as_completed(futs):
            n, d = f.result()
            if d is not None: results[n] = d
            done += 1
            if done % 200 == 0: print('  进度', done, '/', len(items), '通过', len(results), '耗时 %.0fs' % (time.time()-t0))
    print('YouTube 复测通过', len(results), '个，继续 Google 复核...')
    passed_items = [p for p in items if p['name'] in results]
    verified = {}
    if passed_items:
        with concurrent.futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
            futs = {ex.submit(test_one, p, VERIFY_URL, VERIFY_EXPECTED, TEST_TIMEOUT_MS): p
                    for p in passed_items}
            for f in concurrent.futures.as_completed(futs):
                n, d = f.result()
                if d is not None: verified[n] = results[n]
    proc.terminate()
    try: proc.wait(timeout=5)
    except Exception: proc.kill()
    print('YouTube + Google 双通过', len(verified), '个')
    return verified

def fetch_template():
    """每次运行实时从上游仓库拉取模板，实现模板自动更新。"""
    for u in TEMPLATE_URLS:
        b = curl(u, 30)
        if len(b) > 50000:
            return b.decode('utf-8', 'replace'), u
    raise RuntimeError('模板抓取失败: ' + TEMPLATE_REPO)

def build_config(items):
    """基于 Accademia/Clash_Configuration_Template 注入实测节点，保留原 DNS/规则/策略组结构。"""
    text, url = fetch_template()
    tp = os.path.join(BASE, '_tmp_template.yml')
    with open(tp, 'w', encoding='utf-8') as f:
        f.write(text)
    d = yaml_json(tp)
    if not isinstance(d, dict) or not d.get('rules') or not d.get('proxy-groups'):
        raise RuntimeError('模板解析失败: ' + url)
    print('  模板已拉取:', url, len(text), 'bytes')
    names = [p['name'] for p in items]
    name_set = set(names)
    d['proxies'] = items
    # 移除模板自带的 example.com 占位订阅，避免客户端请求无效地址
    d.pop('proxy-providers', None)
    groups = [g for g in d.get('proxy-groups', []) if isinstance(g, dict)]
    auto_name = '🚀.实测可用(YouTube)'
    auto = {'name': auto_name, 'type': 'url-test', 'url': TEST_URL,
            'interval': 300, 'tolerance': 50, 'proxies': list(names)}
    groups = [auto] + groups
    d['proxy-groups'] = groups
    group_names = {g.get('name') for g in groups}
    builtins = {'DIRECT', 'REJECT', 'REJECT-DROP', 'PASS'}
    for g in groups:
        if g is auto: continue
        refs = g.get('proxies') or []
        # 纯直连/分隔占位组保持原样（DNS/NTP/LAN 规则需要）
        if refs and all((x in builtins or str(x).startswith('____')) for x in refs):
            continue
        valid = [x for x in refs if isinstance(x, str) and
                 (x in group_names or x in builtins or x in name_set)]
        # 模板自带的空 VPS/中转链 url-test 组（proxies 为空）补齐实测节点，避免策略链失效
        if g.get('type') in ('url-test', 'fallback', 'load-balance'):
            valid = [x for x in valid if x != 'DIRECT']
            if not valid:
                valid = list(names)
        elif g.get('type') == 'select':
            name = g.get('name') or ''
            # 国内直连/DNS/LAN 等必须走 DIRECT 的组，绝不把自动代理组塞到首位
            if name == '🇨🇳.<Country>--CN' or '--CN' in name or name == '💻.<Lan>' or \
               name == '📡.<DNS>--ChinaDNS':
                valid = ['DIRECT'] + [x for x in valid if x != 'DIRECT']
            else:
                # 业务策略组默认首选实测自动组，并移除 DIRECT 防止误选直连
                valid = [x for x in valid if x != 'DIRECT']
                valid = [auto_name] + [x for x in valid if x != auto_name]
        seen = set(valid)
        for n in names:
            if n not in seen:
                valid.append(n); seen.add(n)
        g['proxies'] = valid
    yaml_dump(d, OUT)
    header = ('# 合并代理订阅 - merge_subs.py 自动生成\n'
              '# 模板来源(每次运行自动更新): %s\n'
              '# 模板文件: [Mobile]-WhiteList-03-Non.AntiAD.yaml\n' % TEMPLATE_REPO)
    with open(OUT, 'r', encoding='utf-8') as f:
        body = f.read()
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(header + body)
    return ''

def main():
    print('== 收集来源 ==')
    sources = collect()
    buckets, stats = [], []
    for tag, text in sources:
        ps, kind = proxies_from_text(text, tag)
        stats.append({'source': tag, 'kind': kind, 'count': len(ps)})
        print('  %-42s %-12s %5d' % (tag[:42], kind, len(ps)))
        if ps: buckets.append((tag, dedupe(ps)))
    allp = [p for _, b in buckets for p in b]
    print('原始节点', len(allp))
    seen, cands = set(), []
    def take(b):
        for p in b:
            k = normalize(p)[1]
            if k and k not in seen:
                seen.add(k); cands.append(p)
                if len(cands) >= CANDIDATE_CAP: return True
        return False
    # 优先：本机自有订阅 + 已验活的小源（含线上精选源）
    for tag, b in buckets:
        if is_priority(tag):
            if take(b): break
    # 剩余额度在大型免费池之间轮询，避免单一来源垄断
    big = [b for tag, b in buckets if not is_priority(tag)]
    idx = [0] * len(big)
    while len(cands) < CANDIDATE_CAP:
        moved = False
        for i, b in enumerate(big):
            while idx[i] < len(b):
                p = b[idx[i]]; idx[i] += 1
                k = normalize(p)[1]
                if k and k not in seen:
                    seen.add(k); cands.append(p); moved = True
                if len(cands) >= CANDIDATE_CAP: break
                if moved: break
            if len(cands) >= CANDIDATE_CAP: break
        if not moved: break
    cands = unique_names(cands)
    print('去重候选', len(cands))
    if not os.path.exists(CORE):
        print('缺少内核', CORE); sys.exit(2)
    results = test_all(cands)
    ok = [p for p in cands if p['name'] in results]
    ok.sort(key=lambda p: results[p['name']])
    # 自有订阅节点优先保底，避免被延迟更低的批量免费节点挤出
    tag_by_name = {}
    for tag, b in buckets:
        for p in b:
            tag_by_name.setdefault(p['name'], tag)
    keep = [p for p in ok if tag_by_name.get(p['name'], '').startswith('own')][:MAX_KEEP]
    for p in ok:
        if len(keep) >= MAX_KEEP: break
        if p not in keep: keep.append(p)
    print('通过测试', len(ok), '保留', len(keep),
          '其中自有节点', sum(1 for p in keep if tag_by_name.get(p['name'], '').startswith('own')))
    if keep: print('最快 5 个:', [(p['name'][:28], results[p['name']]) for p in keep[:5]])
    build_config(keep)
    rep = {'generated': time.strftime('%Y-%m-%d %H:%M:%S'), 'sources': stats,
           'raw': len(allp), 'deduped': len(cands), 'tested': len(cands),
           'passed': len(ok), 'kept': len(keep),
           'top': [{'name': p['name'], 'delay': results[p['name']], 'type': p['type'],
                    'server': p['server'], 'port': p['port']} for p in keep[:10]],
           'output': OUT}
    json.dump(rep, open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('已写出', OUT, os.path.getsize(OUT), 'bytes')

if __name__ == '__main__':
    main()
