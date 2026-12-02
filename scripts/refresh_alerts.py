#!/usr/bin/env python3
"""Refresh official weather and civil-defence alerts for the static site."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "alerts.json"
STATE = ROOT / ".alert-cache" / "alert_state.json"
RETENTION_HOURS = 2
USER_AGENT = "MeteoCard-alerts/1.0 (official public alert feed reader)"
MAX_RESPONSE_BYTES = 25 * 1024 * 1024
SOURCES = {
    "inmet": {
        "name": "INMET",
        "feed": "https://apiprevmet3.inmet.gov.br/avisos/rss",
        "link": "https://alertas2.inmet.gov.br/",
        "host": "apiprevmet3.inmet.gov.br",
    },
    "defesacivil": {
        "name": "Defesa Civil (IDAP)",
        "feed": "https://idapfile.mdr.gov.br/idap/api/rss/cap",
        "link": "https://idap.mdr.gov.br/#/home/inicio",
        "host": "idapfile.mdr.gov.br",
    },
}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def direct_child(element: ET.Element, wanted: str) -> ET.Element | None:
    return next((child for child in element if local_name(child.tag).lower() == wanted.lower()), None)


def child_text(element: ET.Element, wanted: str, default: str = "") -> str:
    child = direct_child(element, wanted)
    if child is None:
        return default
    return " ".join("".join(child.itertext()).split()) or default


def fetch_text(url: str, expected_host: str, timeout: int = 25) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.5",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        final = urllib.parse.urlparse(response.geturl())
        if final.hostname != expected_host:
            raise ValueError("A fonte redirecionou para um domínio inesperado.")
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("A resposta da fonte excedeu o limite de tamanho.")
    return payload.decode("utf-8-sig", errors="replace")


def parse_datetime(value: str) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def polygon_pairs(value: str) -> list[list[float]]:
    points: list[list[float]] = []
    for pair in value.strip().split():
        parts = pair.split(",")
        if len(parts) != 2:
            continue
        try:
            lat, lon = float(parts[0]), float(parts[1])
        except ValueError:
            continue
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            points.append([lat, lon])
    return points if len(points) >= 3 else []


def parse_cap_alert(alert: ET.Element, source_id: str, source_url: str | None = None) -> dict | None:
    status = child_text(alert, "status").lower()
    msg_type = child_text(alert, "msgType").lower()
    identifier = child_text(alert, "identifier")
    if not identifier:
        return None

    info_blocks = [child for child in alert if local_name(child.tag).lower() == "info"]
    if not info_blocks:
        return None
    info = next(
        (block for block in info_blocks if child_text(block, "language").lower().startswith("pt")),
        info_blocks[0],
    )

    areas: list[dict] = []
    for area in (child for child in info if local_name(child.tag).lower() == "area"):
        description = child_text(area, "areaDesc")
        polygons = [polygon_pairs(child_text(area, "polygon")) for child in area if local_name(child.tag).lower() == "polygon"]
        polygons = [poly for poly in polygons if poly]
        geocodes = []
        for geocode in (child for child in area if local_name(child.tag).lower() == "geocode"):
            geocodes.append({
                "name": child_text(geocode, "valueName"),
                "value": child_text(geocode, "value"),
            })
        if description or polygons or geocodes:
            areas.append({"description": description or "Área delimitada pela fonte oficial", "polygons": polygons, "geocodes": geocodes})

    references = child_text(alert, "references")
    return {
        "id": identifier,
        "sourceId": source_id,
        "sender": child_text(info, "senderName") or child_text(alert, "senderName") or child_text(alert, "sender") or SOURCES[source_id]["name"],
        "status": status,
        "msgType": msg_type,
        "scope": child_text(alert, "scope").lower(),
        "sent": child_text(alert, "sent"),
        "effective": child_text(info, "effective"),
        "onset": child_text(info, "onset"),
        "expires": child_text(info, "expires"),
        "event": child_text(info, "event") or "Alerta meteorológico",
        "severity": child_text(info, "severity").title() or "Unknown",
        "urgency": child_text(info, "urgency").title() or "Unknown",
        "certainty": child_text(info, "certainty").title() or "Unknown",
        "areas": areas,
        "references": references,
        "sourceUrl": source_url or SOURCES[source_id]["link"],
    }


def cap_elements_in_text(text: str) -> list[ET.Element]:
    text = text.strip()
    if not text:
        return []
    if "<!DOCTYPE" in text.upper():
        raise ValueError("DOCTYPE não é aceito em documentos CAP.")
    candidates = [text]
    match = re.search(r"<(?:[A-Za-z_][\w.-]*:)?alert\b[\s\S]*?</(?:[A-Za-z_][\w.-]*:)?alert\s*>", text, re.IGNORECASE)
    if match:
        candidates.append(match.group(0))
    for candidate in candidates:
        try:
            root = ET.fromstring(candidate)
        except ET.ParseError:
            continue
        found = [node for node in root.iter() if local_name(node.tag).lower() == "alert"]
        if found:
            return found
    return []


def extract_cap_alerts(xml_text: str) -> list[ET.Element]:
    if "<!DOCTYPE" in xml_text.upper():
        raise ValueError("DOCTYPE não é aceito no feed CAP.")
    root = ET.fromstring(xml_text)
    alerts = [node for node in root.iter() if local_name(node.tag).lower() == "alert"]
    if alerts:
        return alerts

    # Some Atom feeds put each CAP document in a text/html or text/xml content node.
    for entry in (node for node in root.iter() if local_name(node.tag).lower() == "entry"):
        for content in (node for node in entry.iter() if local_name(node.tag).lower() == "content"):
            alerts.extend(cap_elements_in_text("".join(content.itertext())))
    return alerts


def matching_feed_links(feed_text: str) -> list[str]:
    root = ET.fromstring(feed_text)
    root_kind = local_name(root.tag).lower()
    if root_kind not in {"rss", "feed", "rdf"}:
        raise ValueError("Formato do feed INMET não reconhecido.")
    links: list[str] = []
    entry_count = 0
    for entry in root.iter():
        if local_name(entry.tag).lower() not in {"item", "entry"}:
            continue
        entry_count += 1
        for link in (child for child in entry if local_name(child.tag).lower() == "link"):
            value = link.attrib.get("href") or "".join(link.itertext()).strip()
            if not value:
                continue
            value = urllib.parse.urljoin(SOURCES["inmet"]["feed"], value)
            parsed = urllib.parse.urlparse(value)
            if parsed.hostname == SOURCES["inmet"]["host"] and re.fullmatch(r"/avisos/rss/[^/]+/?", parsed.path):
                links.append(value)
    if entry_count and not links:
        raise ValueError("O feed INMET contém avisos, mas nenhum link CAP reconhecido.")
    return list(dict.fromkeys(links))


def is_current_actual(alert: dict, now: dt.datetime) -> bool:
    if alert["status"] != "actual" or alert["scope"] != "public" or alert["msgType"] not in {"alert", "update"}:
        return False
    # The message may be issued before the expected event onset; effective time
    # controls whether the alert message itself is already in force.
    starts = parse_datetime(alert["effective"])
    expires = parse_datetime(alert["expires"])
    if starts and starts > now:
        return False
    if expires and expires <= now:
        return False
    return bool(expires)


def apply_cancellations(records: list[dict]) -> list[dict]:
    cancelled: set[str] = set()
    for alert in records:
        if alert["msgType"] in {"cancel", "update"}:
            for reference in alert["references"].split():
                # CAP references use "sender,identifier,sent" tuples.
                parts = reference.split(",")
                if len(parts) >= 2:
                    cancelled.add(parts[1])
    by_id: dict[str, dict] = {}
    for alert in records:
        if alert["msgType"] == "cancel" or alert["id"] in cancelled:
            continue
        previous = by_id.get(alert["id"])
        if previous is None or (parse_datetime(alert["sent"]) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)) > (
            parse_datetime(previous["sent"]) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        ):
            by_id[alert["id"]] = alert
    return list(by_id.values())


def read_inmet(now: dt.datetime) -> tuple[list[dict], dict]:
    checked_at = now_iso()
    feed = fetch_text(SOURCES["inmet"]["feed"], SOURCES["inmet"]["host"])
    links = matching_feed_links(feed)
    if not links:
        return [], {"status": "ok", "checkedAt": checked_at, "message": "Feed consultado; nenhum aviso publicado."}

    def load_one(url: str) -> list[dict]:
        return [parse_cap_alert(node, "inmet", url) for node in extract_cap_alerts(fetch_text(url, SOURCES["inmet"]["host"]))]

    records: list[dict] = []
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(load_one, link) for link in links]
        for future in concurrent.futures.as_completed(futures):
            try:
                records.extend(alert for alert in future.result() if alert)
            except Exception:
                failed += 1

    if failed and not records:
        raise RuntimeError("Não foi possível ler os avisos CAP do INMET.")
    current = [alert for alert in apply_cancellations(records) if is_current_actual(alert, now)]
    return current, {
        "status": "partial" if failed else "ok",
        "checkedAt": checked_at,
        "message": f"{failed} aviso(s) não puderam ser lidos." if failed else None,
    }


def read_defesacivil(now: dt.datetime) -> tuple[list[dict], dict]:
    checked_at = now_iso()
    feed = fetch_text(SOURCES["defesacivil"]["feed"], SOURCES["defesacivil"]["host"])
    root = ET.fromstring(feed)
    if local_name(root.tag).lower() != "feed":
        raise ValueError("Formato do feed IDAP não reconhecido.")
    entries = [node for node in root.iter() if local_name(node.tag).lower() == "entry"]
    records = [
        alert
        for node in extract_cap_alerts(feed)
        if (alert := parse_cap_alert(node, "defesacivil")) is not None
    ]
    if entries and not records:
        raise ValueError("O feed IDAP contém entradas, mas nenhum aviso CAP legível.")
    current = [alert for alert in apply_cancellations(records) if is_current_actual(alert, now)]
    return current, {"status": "ok", "checkedAt": checked_at, "message": None}


def safe_read(source_id: str, reader, now: dt.datetime) -> tuple[list[dict], dict]:
    try:
        return reader(now)
    except Exception as error:
        if isinstance(error, urllib.error.HTTPError):
            message = f"Resposta HTTP {error.code}."
        elif isinstance(error, urllib.error.URLError):
            message = "Não foi possível conectar à fonte oficial."
        else:
            message = str(error)[:160] or "Erro ao consultar a fonte oficial."
        print(f"{SOURCES[source_id]['name']}: {message}", file=sys.stderr)
        return [], {"status": "error", "checkedAt": now_iso(), "message": message}


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"sources": {}}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(STATE)


def age_hours(timestamp: str, now: dt.datetime) -> float | None:
    parsed = parse_datetime(timestamp)
    if not parsed:
        return None
    return max(0.0, (now - parsed).total_seconds() / 3600)


def main() -> None:
    now = dt.datetime.now(dt.timezone.utc)
    state = load_state()
    saved_sources = state.setdefault("sources", {})
    source_results: dict[str, dict] = {}
    all_alerts: list[dict] = []

    for source_id, reader in (("inmet", read_inmet), ("defesacivil", read_defesacivil)):
        fresh_alerts, status = safe_read(source_id, reader, now)
        previous = saved_sources.get(source_id, {})
        if status["status"] in {"ok", "partial"}:
            # A complete successful empty result is meaningful: it replaces the
            # previous alerts with an empty list rather than preserving old warnings.
            if status["status"] == "ok":
                saved_sources[source_id] = {
                    "checkedAt": status["checkedAt"],
                    "alerts": fresh_alerts,
                }
            else:
                # Partial reads do not overwrite a complete snapshot.
                prior_alerts = previous.get("alerts", [])
                fresh_by_id = {a.get("id"): a for a in fresh_alerts if a.get("id")}
                prior_by_id = {a.get("id"): a for a in prior_alerts if a.get("id")}
                prior_by_id.update(fresh_by_id)
                saved_sources[source_id] = {
                    "checkedAt": previous.get("checkedAt") or status["checkedAt"],
                    "alerts": list(prior_by_id.values()),
                }
            display_alerts = saved_sources[source_id]["alerts"]
            source_results[source_id] = {
                **status,
                "lastSuccessfulAt": saved_sources[source_id]["checkedAt"],
                "retained": False,
            }
        else:
            last_good = previous.get("checkedAt")
            age = age_hours(last_good, now) if last_good else None
            if age is not None and age <= RETENTION_HOURS:
                display_alerts = previous.get("alerts", [])
                source_results[source_id] = {
                    **status,
                    "status": "stale",
                    "checkedAt": last_good,
                    "lastSuccessfulAt": last_good,
                    "retained": True,
                    "message": f"Falha na consulta; último resultado válido preservado por até {RETENTION_HOURS} horas.",
                }
            else:
                display_alerts = []
                source_results[source_id] = {
                    **status,
                    "status": "error",
                    "lastSuccessfulAt": last_good,
                    "retained": False,
                    "message": "Consulta indisponível e último resultado válido ausente ou com mais de 2 horas.",
                }
        all_alerts.extend(display_alerts)

    save_state(state)
    severity_order = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}
    all_alerts.sort(key=lambda alert: (severity_order.get(alert["severity"], 4), alert["expires"], alert["event"]))
    payload = {
        "version": "0.25",
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "sources": {
            source_id: {
                "name": SOURCES[source_id]["name"],
                "feedUrl": SOURCES[source_id]["feed"],
                "sourceUrl": SOURCES[source_id]["link"],
                **source_results[source_id],
            }
            for source_id in SOURCES
        },
        "alerts": all_alerts,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Atualizado MeteoCard 0.25: {len(all_alerts)} aviso(s) preservado(s)/consultado(s).")


if __name__ == "__main__":
    main()
