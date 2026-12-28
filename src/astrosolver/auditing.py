"""Read-only integrity checks for sourced knowledge and local curation."""

from dataclasses import asdict, dataclass
import json
import re
import sqlite3
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AuditFinding:
    check: str
    severity: str
    record: str
    detail: str


def audit_database(
    connection: sqlite3.Connection,
    *,
    journal_path: str | None = None,
) -> dict[str, Any]:
    findings: list[AuditFinding] = []
    _audit_orphan_edges(connection, findings)
    _audit_duplicate_claims(connection, findings)
    _audit_licensing(connection, findings)
    _audit_inference_inputs(connection, findings)
    _audit_locators(connection, findings)
    if journal_path is not None:
        _audit_journal_claims(journal_path, findings)
    counts = {
        severity: sum(item.severity == severity for item in findings)
        for severity in ("error", "warning", "info")
    }
    return {
        "status": "issues_found" if counts["error"] else "ok",
        "finding_counts": counts,
        "findings": [asdict(item) for item in findings],
    }


def _audit_orphan_edges(
    connection: sqlite3.Connection,
    findings: list[AuditFinding],
) -> None:
    rows = connection.execute(
        """
        SELECT edges.concept_id, edges.related_concept_id, edges.source_id
        FROM concept_relationships AS edges
        LEFT JOIN concepts AS source ON source.concept_id = edges.concept_id
        LEFT JOIN concepts AS target
          ON target.concept_id = edges.related_concept_id
        LEFT JOIN sources ON sources.source_id = edges.source_id
        WHERE source.concept_id IS NULL
           OR target.concept_id IS NULL
           OR sources.source_id IS NULL
        ORDER BY edges.concept_id, edges.related_concept_id, edges.source_id
        """
    ).fetchall()
    for source_id, target_id, citation_id in rows:
        findings.append(
            AuditFinding(
                "orphan_graph_edge",
                "error",
                f"concept_relationships:{source_id}->{target_id}",
                f"missing endpoint or source_id={citation_id}",
            )
        )


def _audit_duplicate_claims(
    connection: sqlite3.Connection,
    findings: list[AuditFinding],
) -> None:
    rows = connection.execute(
        """
        SELECT concept_id, name, description, detailed_explanation
        FROM concepts ORDER BY concept_id
        """
    ).fetchall()
    seen: dict[str, tuple[int, str]] = {}
    for concept_id, name, *claims in rows:
        for claim in claims:
            normalized = _normalize_claim(claim)
            if not normalized:
                continue
            previous = seen.get(normalized)
            if previous is not None and previous[0] != concept_id:
                findings.append(
                    AuditFinding(
                        "duplicate_claim",
                        "warning",
                        f"concepts:{previous[0]},{concept_id}",
                        f"identical normalized claim appears under "
                        f"{previous[1]!r} and {name!r}",
                    )
                )
            else:
                seen[normalized] = (concept_id, name)


def _audit_licensing(
    connection: sqlite3.Connection,
    findings: list[AuditFinding],
) -> None:
    rows = connection.execute(
        """
        SELECT document_key, license_id, reuse_status, reuse_notes
        FROM source_documents ORDER BY document_key
        """
    ).fetchall()
    for document_key, license_id, reuse_status, reuse_notes in rows:
        missing = []
        if not license_id or not license_id.strip():
            missing.append("license_id")
        if not reuse_notes or not reuse_notes.strip():
            missing.append("reuse_notes")
        if reuse_status == "unknown":
            missing.append("reuse_status=unknown")
        if missing:
            findings.append(
                AuditFinding(
                    "missing_licensing_fields",
                    "warning",
                    f"source_documents:{document_key}",
                    ", ".join(missing),
                )
            )


def _audit_inference_inputs(
    connection: sqlite3.Connection,
    findings: list[AuditFinding],
) -> None:
    rows = connection.execute(
        """
        SELECT edges.concept_id, source.name, source.verification_status,
               edges.related_concept_id, target.name,
               target.verification_status, edges.relationship_type,
               sources.citation
        FROM concept_relationships AS edges
        JOIN concepts AS source ON source.concept_id = edges.concept_id
        JOIN concepts AS target
          ON target.concept_id = edges.related_concept_id
        JOIN sources ON sources.source_id = edges.source_id
        WHERE lower(edges.relationship_type) IN ('is-a', 'subclass-of')
          AND (source.verification_status != 'verified'
               OR target.verification_status != 'verified')
        ORDER BY edges.concept_id, edges.related_concept_id,
                 edges.source_id
        """
    ).fetchall()
    for source_id, source_name, source_status, target_id, target_name, target_status, relation, citation in rows:
        findings.append(
            AuditFinding(
                "unverified_inference_input",
                "warning",
                f"concept_relationships:{source_id}->{target_id}",
                f"{source_name} ({source_status}) {relation} {target_name} "
                f"({target_status}); source: {citation}",
            )
        )


def _audit_locators(
    connection: sqlite3.Connection,
    findings: list[AuditFinding],
) -> None:
    locator_index: dict[str, list[dict[str, Any]]] = {}
    rows = connection.execute(
        """
        SELECT document_key, locators_json, page_count
        FROM source_documents ORDER BY document_key
        """
    ).fetchall()
    for document_key, raw_locators, page_count in rows:
        try:
            locators = json.loads(raw_locators)
        except (TypeError, json.JSONDecodeError):
            findings.append(
                AuditFinding(
                    "broken_locator",
                    "error",
                    f"source_documents:{document_key}",
                    "locators_json is not valid JSON",
                )
            )
            continue
        if not isinstance(locators, list):
            findings.append(
                AuditFinding(
                    "broken_locator",
                    "error",
                    f"source_documents:{document_key}",
                    "locators_json must contain a list",
                )
            )
            continue
        if not all(isinstance(locator, dict) for locator in locators):
            findings.append(
                AuditFinding(
                    "broken_locator",
                    "error",
                    f"source_documents:{document_key}",
                    "each locator entry must be an object",
                )
            )
            continue
        locator_index[document_key] = locators
        for index, locator in enumerate(locators):
            page = locator.get("page")
            page_number = (
                int(page)
                if isinstance(page, str) and page.isdigit()
                else page
            )
            if (
                isinstance(page_number, int)
                and page_count is not None
                and page_number > page_count
            ):
                findings.append(
                    AuditFinding(
                        "broken_locator",
                        "warning",
                        f"source_documents:{document_key}[{index}]",
                        f"page {page_number} exceeds indexed page_count {page_count}",
                    )
                )
    page_rows = connection.execute(
        """
        SELECT pages.document_key, pages.page_number, pages.section_locator,
               documents.page_count
        FROM source_pages AS pages
        JOIN source_documents AS documents
          ON documents.document_key = pages.document_key
        ORDER BY pages.document_key, pages.page_number
        """
    ).fetchall()
    for document_key, page_number, section, page_count in page_rows:
        if page_count is not None and page_number > page_count:
            findings.append(
                AuditFinding(
                    "broken_locator",
                    "error",
                    f"source_pages:{document_key}:{page_number}",
                    f"page exceeds indexed page_count {page_count}",
                )
            )
            continue
        if section:
            locators = locator_index.get(document_key, [])
            known_sections = {
                locator.get("section")
                for locator in locators
                if isinstance(locator, dict)
            }
            if known_sections and section not in known_sections:
                findings.append(
                    AuditFinding(
                        "broken_locator",
                        "warning",
                        f"source_pages:{document_key}:{page_number}",
                        f"section locator {section!r} is absent from manifest",
                    )
                )


def _audit_journal_claims(
    journal_path: str,
    findings: list[AuditFinding],
) -> None:
    path = Path(journal_path)
    if not path.exists():
        return
    seen: set[tuple[str, str, str]] = set()
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        1,
    ):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            findings.append(
                AuditFinding(
                    "broken_curation_log",
                    "error",
                    f"curation:{line_number}",
                    "record is not valid JSON",
                )
            )
            continue
        if not isinstance(event, dict) or event.get("event") != "approved_claim":
            continue
        key = tuple(
            _normalize_claim(event.get(field))
            for field in ("subject", "text", "source_citation")
        )
        if key in seen:
            findings.append(
                AuditFinding(
                    "duplicate_claim",
                    "warning",
                    f"curation:{line_number}",
                    "duplicate approved claim record",
                )
            )
        seen.add(key)


def _normalize_claim(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value.casefold()).strip()
