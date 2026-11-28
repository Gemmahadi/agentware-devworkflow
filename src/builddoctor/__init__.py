"""BuildDoctor: a read-only CI diagnosis agent.

Developer Workflow track, Agentware 2026. See AGENT.md for the agent
contract and SAFETY.md for the threat model.
"""

from .cli import VERSION

__version__ = VERSION
__all__ = ["__version__"]
