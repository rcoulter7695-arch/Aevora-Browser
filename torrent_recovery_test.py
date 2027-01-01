# Copyright 2026 Randall Coulter, GPL-3.0
"""Torrent auto-recovery tests: stalled/slow detection and tracker intervals."""
import importlib.util
import time
from pathlib import Path
from types import SimpleNamespace

from transfers import (new_recovery_state, recovery_due, recover_torrent,
                       TORRENT_DHT_ROUTERS, make_session)


def status(**kw):
    base = dict(paused=False, is_finished=False, is_seeding=False,
                total_wanted=100_000_000, total_wanted_done=0,
                download_payload_rate=0, num_seeds=2, num_peers=2,
                announcing_to_trackers=False, announce_interval=0.0, next_announce=60.0)
    base.update(kw)
    return SimpleNamespace(**base)


class FakeHandle:
    def __init__(self):
        self.dht = 0
        self.reannounce = 0
        self.status_obj = status()

    def status(self):
        return self.status_obj

    def force_dht_announce(self):
        self.dht += 1

    def force_reannounce(self):
        self.reannounce += 1


class FakeSession:
    def is_dht_running(self):
        return True


# Grace period: a fresh torrent with peers is not nudged in the first 12 seconds.
s = new_recovery_state(0.0)
assert not recovery_due(status(), s, 5.0)
# A fresh torrent with zero peers retries discovery after 1 second, not 12.
s = new_recovery_state(0.0)
assert not recovery_due(status(num_seeds=0, num_peers=0), s, 0.9)
assert recovery_due(status(num_seeds=0, num_peers=0), s, 1.1)
# With still zero peers, the retry cooldown is 2 seconds; tracker gets 30.
h0, sess0 = FakeHandle(), FakeSession()
st0 = status(num_seeds=0, num_peers=0)
assert recover_torrent(h0, sess0, st0, s, 1.1) == ['dht', 'tracker']
assert not recovery_due(st0, s, 2.9)
assert recovery_due(st0, s, 3.2)
assert recover_torrent(h0, sess0, st0, s, 3.2) == ['dht']
assert not recovery_due(st0, s, 4.5)
assert recovery_due(st0, s, 5.3)
# After pausing mid-run, the next resume gets a fresh grace period.
assert not recovery_due(status(paused=True), s, 5.0)
st = status(paused=False, total_wanted_done=4_000_000)
assert not recovery_due(st, s, 20.0)  # first call after resume resets grace
assert not recovery_due(st, s, 25.0)
assert not recovery_due(st, s, 31.0)
assert recovery_due(st, s, 32.1)

# Meaningful progress resets the stall timer.
s = new_recovery_state(0.0)
assert not recovery_due(status(total_wanted_done=1_000_000), s, 13.0)
assert recovery_due(status(total_wanted_done=1_000_000), s, 25.1)

# Slow with few seeds/peers triggers after 6 quiet seconds once past grace.
s = new_recovery_state(0.0)
slow = status(download_payload_rate=10_000, num_seeds=1, num_peers=2, total_wanted_done=100_000)
assert not recovery_due(slow, s, 12.0)
assert recovery_due(slow, s, 18.1)
# Fast speed does not trigger even with few seeds.
s = new_recovery_state(0.0)
fast = status(download_payload_rate=2_000_000, num_seeds=1, num_peers=2, total_wanted_done=100_000)
assert not recovery_due(fast, s, 15.0)

# A stalled torrent nudges DHT and an unresponsive tracker once, then cools down.
h, sess = FakeHandle(), FakeSession()
s = new_recovery_state(0.0)
st = status()
assert recovery_due(st, s, 13.0)
actions = recover_torrent(h, sess, st, s, 13.0)
assert actions == ['dht', 'tracker'], actions
assert h.dht == 1 and h.reannounce == 1 and s['recoveries'] == 1
assert not recovery_due(st, s, 20.0)
assert recovery_due(st, s, 43.1)
assert recover_torrent(h, sess, st, s, 43.1) == ['dht', 'tracker']
assert s['recoveries'] == 2

# A successful tracker interval is respected: no force reannounce while scheduled.
h, sess = FakeHandle(), FakeSession()
s = new_recovery_state(0.0)
st = status(announce_interval=1800.0, next_announce=1700.0)
assert recovery_due(st, s, 13.0)
assert recover_torrent(h, sess, st, s, 13.0) == ['dht']
assert h.reannounce == 0

# An in-flight initial announce is not duplicated.
h, sess = FakeHandle(), FakeSession()
s = new_recovery_state(0.0)
st = status(announcing_to_trackers=True)
assert recovery_due(st, s, 13.0)
assert recover_torrent(h, sess, st, s, 13.0) == ['dht']
assert h.reannounce == 0

# Completed/seeding torrents and paused torrents are never nudged.
for st in (status(is_finished=True), status(is_seeding=True),
           status(total_wanted=100, total_wanted_done=100), status(paused=True)):
    s = new_recovery_state(0.0)
    assert not recovery_due(st, s, 30.0)

# Multiple DHT routers are configured by the desktop session.
sess = make_session()
routers = sess.get_settings().get('dht_bootstrap_nodes', '')
for router in TORRENT_DHT_ROUTERS:
    assert router in routers, (router, routers)

# The isolated worker carries the same policy and runs maintenance without its own timer.
spec = importlib.util.spec_from_file_location(
    'aevora_worker', Path(__file__).resolve().parent / 'vpn' / 'aevora-vpn-worker.py')
worker_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker_mod)
for router in worker_mod.DHT_ROUTERS:
    assert router in TORRENT_DHT_ROUTERS
worker = worker_mod.Worker.__new__(worker_mod.Worker)
worker.session = FakeSession()
worker.handles = {'1': FakeHandle()}
worker.recovery = {'1': worker_mod.new_recovery_state(0.0)}
worker.maintenance(now=5.0)
assert worker.handles['1'].dht == 0
worker.maintenance(now=13.0)
assert worker.handles['1'].dht == 1 and worker.handles['1'].reannounce == 1
assert worker.recovery['1']['recoveries'] == 1
worker.handles['1'].status = lambda: status(announce_interval=600.0, next_announce=500.0)
worker.maintenance(now=43.1)
assert worker.handles['1'].dht == 2 and worker.handles['1'].reannounce == 1
print('Torrent recovery tests passed: stall/slow grace, pause/resume, progress reset, cooldown, DHT nudge, tracker interval respect, worker maintenance')
