"""Short Range Individual: the QM transfer, scored on time, our two boxes alone.

Profile: the same as QM: channel 74, 250 kbps, PA min (10 mW e.i.r.p. on a fixed channel). 2 Mbps was
tried from 27-Nov-26 (shorter airtime, ~10-12 dB less sensitivity) and reverted on 3-Dec-26 (Santiago):
250 kbps keeps the ~+26 dB margin at 70 m. configs/sri.json carries the same values and wins over this
profile.
"""

from .. import p2p
from .qm import PROFILE as QM_PROFILE

PROFILE = dict(QM_PROFILE)


def run(config: dict) -> bool:
    return p2p.run(config, PROFILE, "SRI")
