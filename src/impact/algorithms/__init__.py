"""The six execution strategies, by stable ID."""

from . import adaptive, always_full, always_incremental, exploration, learned, threshold

STRATEGIES = {module.ID: module for module in
              (always_full, always_incremental, threshold, exploration, adaptive, learned)}
