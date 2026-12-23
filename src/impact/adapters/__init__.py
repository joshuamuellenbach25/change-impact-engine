"""Three read-only adapters with one common shape."""

from .base import Adapter, NotSupported, Provenance, SourceLink, SourceRecord, SourceRevision
from .engineering import EngineeringAdapter
from .manufacturing import ManufacturingAdapter
from .registry import RegistryAdapter

ADAPTERS = {"engineering": EngineeringAdapter, "manufacturing": ManufacturingAdapter,
            "registry": RegistryAdapter}
