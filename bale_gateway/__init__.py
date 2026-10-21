"""Bale platform plugin for Hermes Agent."""

def register(ctx):
    from .adapter import register as register_platform
    return register_platform(ctx)
