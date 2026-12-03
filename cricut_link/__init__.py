"""Direct link to Cricut Explore family cutters.

Layers, strictly separated:

  * :mod:`cricut_link.drivers` - byte transports (serial, Bluetooth RFCOMM)
  * :mod:`cricut_link.wire`    - the Cricut wire protocol (framing, AES session)
  * :mod:`cricut_link.printers`- machine behaviour (Explore Air 2: motion, ritual)
  * :mod:`cricut_link.geometry`- SVG -> polylines (plugin support)
  * :mod:`cricut_link.runner`  - glue: job dict -> driver + printer

Verified on a Cricut Explore Air 2 (machine type 10, "HELIUM2") over Bluetooth
SPP and USB CDC.
"""

from .drivers import SerialTransport, open_transport  # noqa: F401
from .printers import CutJob, CutResult, ExploreAir2  # noqa: F401
from .wire import MACHINE_NAMES, MACHINE_TYPE_HELIUM2, Session  # noqa: F401
from .wire import base_buffer, kek_for_type  # noqa: F401

__version__ = "0.3.0"
