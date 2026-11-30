"""Model access. One client per configured role."""

from thinkshelf.core.llm.client import LLMError, ModelClient

__all__ = ["LLMError", "ModelClient"]
