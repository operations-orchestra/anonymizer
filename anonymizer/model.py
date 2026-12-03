"""Pass 2 interface: a local model that finds the names Pass 1 missed (design, "Pass 2: model contract").

The model reads Pass 1's rewritten text (``Pass1Result.text``), never the original, so names
Pass 1 replaced never reach it (dev-plan Q22). It returns spans only; the code does the
replacement (``replace.pass2``).
"""
from __future__ import annotations

import ipaddress
import re
import threading
from typing import Any, Callable, Iterable, Optional, Protocol, Sequence, Union, runtime_checkable
from urllib.parse import urlsplit

from .types import Pass1Result, Span
from .wordlists import jargon_terms

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]

# Private networks accepted without an allowlist: RFC 1918. Loopback is checked separately.
RFC1918: tuple[Network, ...] = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
LOCAL_NAMES = frozenset({"localhost"})

# The default spaCy pipeline of Pass 2 (Q53, superseding Q40's en_core_web_sm, which stays a setting).
DEFAULT_PIPELINE = "en_core_web_trf"


class Pass2Unavailable(RuntimeError):
    """Pass 2 failed, timed out, or broke its contract. The record is held back (Q16):
    the caller must not forward it, since Pass 1 output alone never reaches the Record.
    The message names the failure only, never the record's text."""


class EndpointRefused(ValueError):
    """The Pass 2 endpoint is not on this machine or a private network: raw text must not go there."""


@runtime_checkable
class SpanModel(Protocol):
    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        """Spans in ``text`` that name a person, or might.

        ``text`` is ``Pass1Result.text`` and ``hints`` are ``Pass1Result.hints``; every span
        returned, like every hint, indexes ``text``. Raise on any failure, timeouts included:
        the record is then held back (Q16).
        """
        ...


class StubModel:
    """Finds nothing. Stands in for the model until the team chooses one (design, open section)."""

    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        return []


class CombinedModel:
    """The spans of several finders together (Q64): ``trf`` and Qwen3-8B miss different people.

    Overlapping spans are merged later, when Pass 2 writes them (``replace.pass2``). If any part
    raises, so does this, and the record is held back (Q16). ``missing`` gathers the names the LLM
    parts dropped (``finder.LlamaSpanModel.missing``), for the probes.
    """

    def __init__(self, *models: "SpanModel"):
        if len(models) < 2:
            raise ValueError("a combined finder needs at least two finders")
        self.models = models

    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        return [s for m in self.models for s in m.find(text, hints)]

    @property
    def missing(self) -> list[str]:
        return [n for m in self.models for n in getattr(m, "missing", ())]


class ModelLoadError(RuntimeError):
    """The Pass 2 model did not load. Start-up stops (Q41): no record may be anonymized without it."""


class SpacyModel:
    """Pass 2 with spaCy named-entity recognition (option D of the design vote, Q32).

    Only PERSON entities are returned, as ``Span(kind="name", reason="model")`` (Q35); the other
    entity types are left alone. A PERSON span whose text is a ``jargon.txt`` entry, compared as
    written (case-sensitive), is dropped (Q39).

    ``model`` is the name of an installed spaCy pipeline, default ``en_core_web_trf`` (Q53);
    ``en_core_web_sm`` stays a setting (Q40). It is loaded once, here, in this
    process: nothing is sent anywhere, so no endpoint check is needed. A pipeline that does not
    load raises ``ModelLoadError`` (Q41).
    """

    def __init__(self, model: str = DEFAULT_PIPELINE, jargon: Optional[Iterable[str]] = None):
        self.model = model
        self.jargon = jargon_terms() if jargon is None else frozenset(jargon)
        try:
            import spacy
            self._nlp = spacy.load(model)
        except Exception as e:
            raise ModelLoadError(f"spaCy pipeline {model!r} did not load ({type(e).__name__}): "
                                 "Pass 2 cannot start") from e

    @property
    def nlp(self) -> Any:
        """The loaded pipeline, so a tag referee can share it (``setups``) instead of loading it again."""
        return self._nlp

    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        return [Span(e.start_char, e.end_char, e.text, "name", "model")
                for e in self._nlp(text).ents if e.label_ == "PERSON" and e.text not in self.jargon]


def _allowlist(allow: Iterable[str]) -> tuple[tuple[Network, ...], tuple[str, ...]]:
    """Split the allowlist into networks and internal domain names, refusing over-broad entries."""
    nets: list[Network] = []
    domains: list[str] = []
    for entry in allow:
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            domain = entry.strip().rstrip(".").lower()
            if domain.count(".") < 2:
                raise ValueError(f"allowlisted domain {entry!r} is too broad: give an internal host or subdomain "
                                 "(at least three labels, e.g. gpu.cms.example.org)") from None
            domains.append(domain)
        else:
            if net.is_global or net.prefixlen == 0:
                raise ValueError(f"allowlisted network {entry!r} reaches the public internet")
            nets.append(net)
    return tuple(nets), tuple(domains)


def _is_local_ip(ip: Union[ipaddress.IPv4Address, ipaddress.IPv6Address], nets: Sequence[Network]) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return True
    return any(ip.version == n.version and ip in n for n in (*RFC1918, *nets))


def check_endpoint(url: str, allow: Iterable[str] = ()) -> str:
    """Return ``url`` if Pass 2 may send raw text there; raise ``EndpointRefused`` otherwise.

    Accepted: ``localhost``, a loopback address, an RFC 1918 address, or a host on the
    ``allow`` list. Each ``allow`` entry is a non-public network (``100.64.0.0/10``) or an
    internal domain name, which admits itself and its subdomains. Host names are compared
    as written: nothing is resolved, so the check needs no network and cannot be redirected
    by DNS. The scheme must be ``http`` or ``https``.
    """
    nets, domains = _allowlist(allow)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # raises on a malformed port
    except ValueError:
        host = None
        parts = None
    if parts is None or parts.scheme not in ("http", "https") or not host:
        raise EndpointRefused("Pass 2 endpoint must be an http(s) URL with a host")
    host = host.rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ok = host in LOCAL_NAMES or any(host == d or host.endswith("." + d) for d in domains)
    else:
        ok = _is_local_ip(ip, nets)
    if not ok:
        raise EndpointRefused(f"Pass 2 endpoint host {host!r} is not loopback, RFC 1918 or allowlisted: "
                              "raw text may go only to a model on this machine or the experiment's network")
    return url


class DeadlineExceeded(TimeoutError):
    """A Pass 2 call did not return within its deadline."""


def call_with_deadline(fn: Callable[[], Any], deadline: Optional[float]) -> Any:
    """``fn()``, or ``DeadlineExceeded`` if it has not returned after ``deadline`` seconds.

    ``fn`` runs in a daemon thread, so a client that hangs without raising cannot block the
    caller: the record is held back and the thread is left to end on its own (it cannot be
    killed). ``deadline`` ``None`` calls ``fn`` directly, in this thread.
    """
    if deadline is None:
        return fn()
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as e:  # handed to the caller below
            box["error"] = e

    t = threading.Thread(target=target, name="pass2-call", daemon=True)
    t.start()
    t.join(deadline)
    if t.is_alive():
        raise DeadlineExceeded(f"no answer within the {deadline:g} s deadline")
    if "error" in box:
        raise box["error"]
    return box["value"]


# A detector or channel name (LV-HB, HB_P): all-caps segments of at most 4 characters joined by
# - _ or /. A longer segment (MARIE-CLAIRE) and a single word (HB) do not match.
DETECTOR_NAME = re.compile(r"[A-Z0-9]{1,4}(?:[-_/][A-Z0-9]{1,4})+")


def not_a_name(span: Span) -> bool:
    """A finder span that holds a digit (Run 900015, ch13, LV-HB-01, Mark 1) or is a detector name.

    No person's name holds a digit, so such a span is a run, fill, channel or product number,
    whatever the finder says. Applied to every finder in ``run_pass2``, next to the jargon filter (Q39).
    """
    return any(c.isdigit() for c in span.text) or DETECTOR_NAME.fullmatch(span.text) is not None


def run_pass2(model: SpanModel, result: Pass1Result, deadline: Optional[float] = None) -> tuple[Span, ...]:
    """Ask ``model`` for spans in ``result.text``; raise ``Pass2Unavailable`` on any failure.

    A failure is any exception from the model (its own timeouts included), no answer within
    ``deadline`` seconds (``call_with_deadline``; ``None`` waits for ever), or output that is
    not a list of spans that fit ``result.text``. Spans that are ``not_a_name`` are then dropped.
    """
    try:
        spans = call_with_deadline(lambda: model.find(result.text, result.hints), deadline)
    except DeadlineExceeded as e:
        raise Pass2Unavailable(f"Pass 2 missed its deadline ({e}); record held back") from e
    except Exception as e:
        raise Pass2Unavailable(f"Pass 2 failed ({type(e).__name__}); record held back") from e
    if not isinstance(spans, (list, tuple)) or not all(isinstance(s, Span) for s in spans):
        raise Pass2Unavailable(f"Pass 2 returned {type(spans).__name__}, not a list of spans; record held back")
    for s in spans:
        if result.text[s.start:s.end] != s.text:
            raise Pass2Unavailable(f"Pass 2 returned a span at [{s.start}, {s.end}) that does not fit the "
                                   "text it read; record held back")
    return tuple(s for s in spans if not not_a_name(s))
