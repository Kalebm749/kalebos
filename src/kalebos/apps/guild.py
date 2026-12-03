"""Guild: the network environment, over NetworkManager and the Linux network stack (ip, ss, /proc/net)."""
import json
import os
import re
import shutil
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, run_args, nm, is_online, ip_addresses
from .base import NativeApp
from .util import clock

HOST = re.compile(r'^[A-Za-z0-9._\-]{1,100}$')


def tcp_ms(host, port=443, timeout=2.0):
    t = time.time()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return (time.time() - t) * 1000
    except OSError:
        return None


class App(NativeApp):
    name = 'Guild'
    summary = 'The network environment: topology, device discovery, connections, bandwidth, latency, diagnostics, Wi-Fi, history, secure remote management.'
    capabilities = ['network', 'wifi', 'latency', 'bandwidth', 'connections', 'devices', 'diagnose network', 'ssh', 'remote', 'topology', 'internet']
    permissions = ['stream.read', 'network', 'exec']

    def ip_json(self, *args):
        code, out = run_args(['ip', '-j'] + list(args), 8)
        try:
            return json.loads(out) if code == 0 else []
        except ValueError:
            return []

    # ---- facts ----
    def interfaces(self):
        res = []
        for i in self.ip_json('addr'):
            if i.get('ifname') == 'lo':
                continue
            v4 = [a['local'] for a in i.get('addr_info', []) if a.get('family') == 'inet']
            res.append({'name': i['ifname'], 'state': i.get('operstate', '?').lower(), 'ips': v4, 'mac': i.get('address', '')})
        return res

    def gateway(self):
        for r in self.ip_json('route'):
            if r.get('dst') == 'default':
                return r.get('gateway'), r.get('dev')
        return None, None

    def neighbors(self):
        out = []
        for n in self.ip_json('neigh'):
            if n.get('lladdr') and n.get('state', ['?'])[0] in ('REACHABLE', 'STALE', 'DELAY', 'PROBE', 'PERMANENT'):
                out.append({'ip': n['dst'], 'mac': n['lladdr'], 'dev': n.get('dev'), 'state': n['state'][0].lower()})
        return out

    # ---- views ----
    def topology(self):
        """A circuit-style wiring diagram of the network. Voltage = reachable (5 V) or not (0 V)."""
        ifs = self.interfaces()
        gw, gdev = self.gateway()
        dns = [l.split()[1] for l in open('/etc/resolv.conf').read().splitlines() if l.startswith('nameserver') and len(l.split()) > 1] if os.path.exists('/etc/resolv.conf') else []
        nodes, edges, volts = [], [], []

        def add(name, kind, col, row, v):
            nodes.append({'id': len(nodes), 'name': name[:12], 'kind': kind, 'col': col, 'row': row})
            volts.append(v)
            return len(nodes) - 1
        me = add('this machine', 'Battery', 0, 0, 5.0)
        row = 0
        gwid = None
        for i in ifs:
            n = add(i['name'], 'Switch', 1, row, 5.0 if i['state'] == 'up' else 0.0)
            edges.append((me, n))
            if gw and i['name'] == gdev:
                up = tcp_ms(gw, 53, 1.0) is not None or any(x['ip'] == gw for x in self.neighbors())
                gwid = add('gw ' + gw, 'Resistor', 2, row, 5.0 if up else 0.0)
                edges.append((n, gwid))
            row += 1
        if gwid is not None:
            net = add('internet', 'Lamp', 3, 0, 5.0 if is_online(1.5) else 0.0)
            edges.append((gwid, net))
            for k, d in enumerate(dns[:3]):
                dn = add('dns ' + d, 'Out', 3, k + 1, 5.0 if tcp_ms(d, 53, 1.0) is not None else 0.0)
                edges.append((gwid, dn))
        d = {'kind': 'circuit', 'name': 'network', 'nodes': nodes, 'edges': edges, 'frames': [volts], 'events': [], 'live': False}
        txt = '\n'.join(f"{i['name']}  {i['state']}  {', '.join(i['ips']) or '-'}" for i in ifs) + f"\ngateway {gw or '-'}  dns {', '.join(dns) or '-'}"
        return [d, Card('Topology', txt)]

    def devices(self, scan=False):
        if scan:
            self.require('network')
            gwip = [i['ips'][0] for i in self.interfaces() if i['ips'] and i['state'] == 'up']
            if gwip:
                base = '.'.join(gwip[0].split('.')[:3])
                with ThreadPoolExecutor(32) as ex:
                    list(ex.map(lambda n: run_args(['ping', '-c1', '-W1', f'{base}.{n}'], 3) if shutil.which('ping') else tcp_ms(f'{base}.{n}', 80, 0.3), range(1, 255)))
        rows = [[n['ip'], n['mac'], n['dev'], n['state']] for n in self.neighbors()]
        self.publish('devices-seen', f'{len(rows)} devices', count=len(rows))
        return Table(['address', 'mac', 'interface', 'state'], rows) if rows else Card('No devices seen yet', 'Say  guild scan  to probe your local network.')

    def connections(self):
        code, out = run_args(['ss', '-tunpH'], 8)
        rows = []
        for l in out.splitlines():
            f = l.split()
            if len(f) >= 6 and f[1] in ('ESTAB', 'UNCONN') or (len(f) >= 6 and f[0] in ('tcp', 'udp')):
                proc = re.search(r'\("([^"]+)"', l)
                rows.append([f[0], f[4], f[5], proc.group(1) if proc else '-', f[1]])
        return Table(['proto', 'local', 'remote', 'program', 'state'], rows[:30]) if rows else Card('No connections', '')

    def bandwidth(self, secs=2):
        def snap():
            d = {}
            for line in open('/proc/net/dev').read().splitlines()[2:]:
                name, data = line.split(':')
                f = data.split()
                d[name.strip()] = (int(f[0]), int(f[8]))
            return d
        a = snap()
        time.sleep(float(secs))
        b = snap()
        rows = [[n, f'{(b[n][0] - a[n][0]) / secs / 1024:.1f} KB/s', f'{(b[n][1] - a[n][1]) / secs / 1024:.1f} KB/s', f'{b[n][0] / 1048576:.0f} / {b[n][1] / 1048576:.0f} MB'] for n in b if n != 'lo']
        return Table(['interface', 'down', 'up', 'total in/out'], rows)

    def latency(self, host=''):
        self.require('network')
        gw, _ = self.gateway()
        targets = [(str(host), 443)] if host else [(gw, 53)] * bool(gw) + [('1.1.1.1', 53), ('8.8.8.8', 53)]
        rows = []
        for h, p in targets:
            if not HOST.match(str(h)):
                raise KalebError('bad host name')
            samples = [tcp_ms(h, p, 2.0) for _ in range(3)]
            ok = [s for s in samples if s is not None]
            rows.append([f'{h}:{p}', f'{min(ok):.0f} ms' if ok else 'unreachable', f'{sum(ok) / len(ok):.0f} ms' if ok else '-', f'{3 - len(ok)}/3 lost'])
            self.publish('probe', f'{h} {min(ok):.0f}ms' if ok else f'{h} unreachable', host=h, ms=round(min(ok), 1) if ok else None)
        return Table(['target', 'best', 'average', 'loss'], rows)

    def diagnose(self):
        steps = []
        ifs = [i for i in self.interfaces() if i['state'] == 'up']
        steps.append(['link', '✓' if ifs else '✗', ', '.join(i['name'] for i in ifs) or 'no interface is up'])
        ips = ip_addresses()
        steps.append(['address', '✓' if ips else '✗', ', '.join(a for _, a in ips) or 'no IP address (DHCP failed?)'])
        gw, dev = self.gateway()
        steps.append(['gateway', '✓' if gw and (tcp_ms(gw, 53, 1) is not None or any(n['ip'] == gw for n in self.neighbors())) else '✗', gw or 'no default route'])
        try:
            t = time.time()
            socket.gethostbyname('debian.org')
            steps.append(['dns', '✓', f'resolved in {(time.time() - t) * 1000:.0f} ms'])
        except OSError:
            steps.append(['dns', '✗', 'cannot resolve names'])
        m = tcp_ms('1.1.1.1', 443, 2)
        steps.append(['internet', '✓' if m else '✗', f'{m:.0f} ms' if m else 'cannot reach the internet'])
        first_bad = next((s[0] for s in steps if s[1] == '✗'), None)
        hint = {'link': 'Plug in a cable or:  wifi scan', 'address': 'Reconnect:  wifi reconnect', 'gateway': 'The router is not answering.',
                'dns': 'Try another DNS server.', 'internet': 'Your network is up but cannot reach out.'}.get(first_bad, 'Everything checks out.')
        self.publish('diagnosed', hint, ok=first_bad is None)
        return [Table(['step', '', 'result'], steps), Card('Verdict', hint)]

    def wifi_status(self):
        code, out = nm(['-t', '-f', 'ACTIVE,SSID,SIGNAL,SECURITY', 'dev', 'wifi'])
        rows = []
        for l in str(out).splitlines():
            f = l.replace('\\:', '\0').split(':')
            if len(f) >= 4:
                rows.append([('● ' if f[0] == 'yes' else '') + f[1].replace('\0', ':'), f[2] + '%', f[3] or 'open'])
        return Table(['network', 'signal', 'security'], rows[:15]) if rows else Card('No Wi-Fi', 'No wireless adapter or no networks in range. Wired networks connect on their own.')

    def history(self):
        rows = [[clock(e['ts'], True), e['text']] for e in self.stream.visible() if e['kind'] == 'event' and (e.get('data') or {}).get('source') == 'guild' and e['data'].get('type') in ('connected', 'disconnected', 'diagnosed')]
        return Table(['when', 'what'], rows[-25:]) if rows else Card('No connection history yet', 'Changes in connectivity are recorded as they happen.')

    # ---- remote management (SSH keys only; never passwords) ----
    def remotes(self):
        return self.load_state({}).get('remotes', {})

    def remote_add(self, name, target):
        if not re.match(r'^[A-Za-z0-9._\-]+@[A-Za-z0-9._\-]+$', str(target)):
            raise KalebError('target looks like  user@host')
        st = self.load_state({})
        st.setdefault('remotes', {})[str(name).lower()] = str(target)
        self.save_state(st)
        self.publish('remote-added', f'{name} = {target}', name=str(name))
        return Card('Remote saved', f'{name} → {target}\nKeys only. Make one with  guild remote key  and put it on the machine.')

    def remote_key(self):
        p = os.path.expanduser('~/.ssh/id_ed25519')
        if not os.path.exists(p):
            os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
            code, out = run_args(['ssh-keygen', '-t', 'ed25519', '-N', '', '-f', p, '-C', 'kalebos'], 20)
            if code != 0:
                raise KalebError('ssh-keygen failed: ' + out[:80])
        return Card('Your public key', open(p + '.pub').read().strip() + '\n\nAdd this line to ~/.ssh/authorized_keys on the remote machine.')

    def remote_run(self, name, cmd):
        self.require('exec')
        self.require('network')
        tgt = self.remotes().get(str(name).lower())
        if not tgt:
            raise KalebError(f"no remote '{name}'. Add one:  guild remote add <name> user@host")
        if not shutil.which('ssh'):
            raise KalebError('ssh is not installed: install openssh-client')
        code, out = run_args(['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=8', tgt, str(cmd)], 60)
        self.publish('remote-run', f'{name}: {str(cmd)[:60]}', remote=str(name), ok=code == 0)
        return Card(f'{name}: {cmd}', out[-1500:] or '(no output)') if code == 0 else Card('Remote command failed', f'exit {code}\n{out[-400:]}\nKeys only: check  guild remote key')

    def remote_list(self):
        r = self.remotes()
        return Table(['name', 'target'], [[k, v] for k, v in r.items()]) if r else Card('No remotes', 'guild remote add office me@office.example')

    # ---- watcher: connection history ----
    def start(self):
        def loop():
            last = None
            while True:
                try:
                    code, out = nm(['-t', '-f', 'DEVICE,STATE,CONNECTION', 'dev'])
                    cur = {l.split(':')[0]: (l.split(':')[1], l.split(':')[2] if len(l.split(':')) > 2 else '') for l in str(out).splitlines() if l.count(':') >= 1 and not l.startswith('lo')}
                    if last is not None and self.session.stream.cursor is None:
                        for dev, (st, con) in cur.items():
                            if last.get(dev, (None,))[0] != st:
                                typ = 'connected' if st == 'connected' else 'disconnected' if st in ('disconnected', 'unavailable') else None
                                if typ:
                                    self.publish(typ, f'{dev} {st} {con}'.strip(), device=dev, connection=con)
                    last = cur
                except Exception:
                    pass
                time.sleep(10)
        if shutil.which('nmcli') and not os.environ.get('KALEBOS_NO_SAMPLER'):
            threading.Thread(target=loop, daemon=True).start()

    def api(self):
        return {'interfaces': Prop(lambda: self.interfaces()), 'connections': Prop(lambda: [{'text': ' '.join(r)} for r in (self.connections().rows if hasattr(self.connections(), 'rows') else [])]),
                'neighbors': Prop(lambda: self.neighbors()), 'gateway': Prop(lambda: self.gateway()[0] or ''), 'online': Prop(is_online),
                'latency': Builtin('latency', lambda h='': self.latency(h)), 'diagnose': Prop(self.diagnose), 'topology': Prop(self.topology)}

    def intents(self):
        return [
            (['guild', 'network map'], 'guild - the network environment', lambda: self.topology()),
            (['guild devices', 'devices'], 'guild devices - who is on the network', lambda: self.devices(False)),
            (['guild scan'], 'guild scan - probe the local network for devices', lambda: self.devices(True)),
            (['guild connections', 'connections'], 'guild connections - open connections and the programs behind them', self.connections),
            (['guild bandwidth', 'bandwidth'], 'guild bandwidth - current throughput', self.bandwidth),
            (['guild latency', 'guild latency {host}', 'latency'], 'guild latency [host] - round-trip times', lambda h=None: self.latency(h or '')),
            (['guild diagnose', 'diagnose network', 'why is the internet down'], 'guild diagnose - step-by-step network diagnosis', self.diagnose),
            (['guild wifi'], 'guild wifi - networks in range', self.wifi_status),
            (['guild history'], 'guild history - connection history', self.history),
            (['guild remote key'], 'guild remote key - your SSH public key', self.remote_key),
            (['guild remote add {name} {target}'], 'guild remote add <name> user@host', self.remote_add),
            (['guild remotes'], 'guild remotes - saved machines', self.remote_list),
            (['guild remote {name} run {cmd}'], 'guild remote <name> run <command> - over SSH keys', self.remote_run),
        ]
