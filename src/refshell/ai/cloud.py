"""Shared provider selection and expiring interactive consent."""

import hashlib
import os
import re
import time
from collections.abc import Callable

from refshell.ai import providers
from refshell.ai.contracts import Provider
from refshell.core.models import RefError

type Approve = Callable[[str, str], bool]


def check(approve: Approve, description: str, action: str) -> bool:
    token = hashlib.sha256(description.encode()).hexdigest()[:12]
    start = time.monotonic()
    answer = approve(description, action + " " + token)
    if time.monotonic() - start > 120:
        raise RefError("approval_expired", "Approval expired. Run the command again.", 5)
    return answer


def select(provider: str, model: str | None) -> tuple[str, str | None, str]:
    provider = provider.lower()
    if provider == "groq":
        label = "Groq"
        key_name = "GROQ_API_KEY"
        model = model or os.environ.get("REFSHELL_GROQ_MODEL") or providers.GROQ_MODELS[0]
        if model not in providers.GROQ_MODELS:
            raise RefError(
                "invalid_model", "Supported Groq models are " + ", ".join(providers.GROQ_MODELS)
            )
    elif provider == "openai":
        label = "OpenAI"
        key_name = "OPENAI_API_KEY"
        model = model or os.environ.get("REFSHELL_OPENAI_MODEL")
        if model and (
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,100}", model)
            or model.lower().startswith(("sk-", "gsk_"))
            or model in (os.environ.get("OPENAI_API_KEY"), os.environ.get("GROQ_API_KEY"))
        ):
            raise RefError("invalid_model", "Use an OpenAI model identifier.")
    else:
        raise RefError("invalid_provider", "Choose --provider openai or --provider groq.")
    return label, model, key_name


def prepare(
    label: str, model: str | None, key_name: str, prompt_key: Callable[[], str]
) -> Callable[[], Provider]:
    """Check credentials locally and defer construction until after consent."""
    provider = label.lower()
    if not model:
        raise RefError("ai_model", "Specify --model or set REFSHELL_OPENAI_MODEL.", 7)
    key = os.environ.get(key_name, "").strip()
    if provider == "groq" and not key:
        key = prompt_key()
    if (
        not key
        or not key.isascii()
        or not key.isprintable()
        or " " in key
        or (provider == "groq" and not key.startswith("gsk_"))
        or (provider == "openai" and key.startswith("gsk_"))
    ):
        raise RefError("ai_key", f"Set a valid {key_name} for {label}.", 7)
    adapter = providers.GroqProvider if provider == "groq" else providers.OpenAIProvider
    return lambda: adapter(model, key)
