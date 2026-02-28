"""
Shared LLM configuration for the project.
Ensures all LLM usage is Gemini-based and consistent.
"""
import os
import concurrent.futures
from pathlib import Path
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

# Load .env or .env.local from the backend directory
_backend_dir = Path(__file__).resolve().parent.parent
for _env_name in (".env", ".env.local"):
    _env_path = _backend_dir / _env_name
    if _env_path.exists():
        load_dotenv(_env_path, override=True)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "30"))
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "0"))
GEMINI_HARD_TIMEOUT = float(os.getenv("GEMINI_HARD_TIMEOUT", "45"))

# Shared thread-pool for LLM calls — prevents runaway threads
_llm_executor = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="llm")


def get_gemini_llm(temperature: float = 0) -> ChatGoogleGenerativeAI:
    """Return a Gemini LLM client with shared project defaults."""
    return ChatGoogleGenerativeAI(
        model=GEMINI_MODEL,
        temperature=temperature,
        google_api_key=os.getenv("GOOGLE_API_KEY"),
        timeout=GEMINI_TIMEOUT_SECONDS,
        max_retries=GEMINI_MAX_RETRIES,
    )


def safe_llm_invoke(llm: ChatGoogleGenerativeAI, prompt: str, timeout: float | None = None) -> str:
    """Invoke the LLM with a hard timeout that overrides langchain's internal retries.

    Returns the response content string, or raises TimeoutError / Exception.
    This prevents the pipeline from hanging when Gemini returns 429/403
    and langchain's _chat_with_retry does exponential backoff internally.
    """
    hard_timeout = timeout or GEMINI_HARD_TIMEOUT
    future = _llm_executor.submit(llm.invoke, prompt)
    try:
        result = future.result(timeout=hard_timeout)
        return getattr(result, "content", str(result))
    except concurrent.futures.TimeoutError:
        future.cancel()
        raise TimeoutError(f"LLM call timed out after {hard_timeout}s")


def safe_llm_invoke_with_retry(
    llm: ChatGoogleGenerativeAI,
    prompt: str,
    timeout: float | None = None,
    max_retries: int = 1,
) -> str:
    """Like safe_llm_invoke but retries on TimeoutError.

    WHY: A single LLM timeout should not produce a permanent UNDETERMINED —
    one retry captures transient 429 / network hiccups without infinite loops.
    """
    last_error: Exception | None = None
    for attempt in range(1 + max_retries):
        try:
            return safe_llm_invoke(llm, prompt, timeout)
        except TimeoutError as exc:
            last_error = exc
            if attempt < max_retries:
                continue
            raise
    raise last_error  # type: ignore[misc]  # unreachable but keeps mypy happy
