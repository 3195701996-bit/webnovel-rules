"""Map the active EPUB package's readership declarations to the public OPDS audience rules."""
from zipfile import BadZipFile, ZipFile

from lxml import etree

from . import opds
from .epub_import import _package

_OPF = "{http://www.idpf.org/2007/opf}"
_DC = "http://purl.org/dc/elements/1.1/"
_TERMS = "http://purl.org/dc/terms/"
_META_TAGS = ("meta", _OPF + "meta")
_PREFIXES = {"dc": _DC, "dcterms": _TERMS, "schema": "http://schema.org/"}
_FIELDS = {_DC + "audience": "audience", _TERMS + "audience": "audience",
           _TERMS + "educationLevel": "audience"}
_FIELDS.update({ns + field: field for ns in opds._SCHEMA for field in (
    "audience", "audienceType", "educationalRole", "typicalAgeRange", "suggestedMinAge", "suggestedMaxAge")})


def _field(node, prefixes):
    if node.tag in _META_TAGS:
        term = (node.get("property") or node.get("name") or "").strip()
        if term in _FIELDS:
            return _FIELDS[term]
        prefix, _, local = term.partition(":")
        if not local:  # Legacy Dublin Core HTML-style metadata, e.g. name="DC.audience".
            prefix, _, local = term.partition(".")
            if prefix.lower() not in ("dc", "dcterms"):
                return None
            prefix, local = prefix.lower(), local.lower()
        namespace = prefixes.get(prefix, node.nsmap.get(prefix, _PREFIXES.get(prefix, "")))
        return _FIELDS.get(namespace + local)
    if isinstance(node.tag, str):
        name = etree.QName(node)
        return _FIELDS.get((name.namespace or "") + name.localname)
    return None


def _declares_low_age_readership(root):
    meta = root.find("{*}metadata")
    if root.tag not in ("package", _OPF + "package") or meta.tag not in ("metadata", _OPF + "metadata"):
        return False
    tokens = iter(root.get("prefix", "").split())
    prefixes = {prefix[:-1]: uri for prefix, uri in zip(tokens, tokens) if prefix.endswith(":")}
    containers = [meta]
    if root.get("version") == "2.0":
        containers.extend(node for node in meta if node.tag in (
            "dc-metadata", "x-metadata", _OPF + "dc-metadata", _OPF + "x-metadata"))
    fields = [(node, field) for parent in containers for node in parent
              if (field := _field(node, prefixes))]
    audiences = {"#" + node.get("id") for node, field in fields
                 if field == "audience" and node.get("id") and "refines" not in node.attrib}
    labels, bands, bounds = [], [], {}

    def collect(field, value, group):
        if not value or not value.strip():
            return
        if field == "typicalAgeRange":
            bands.append(opds._child_age_range(value))
        elif field in ("suggestedMinAge", "suggestedMaxAge"):
            bounds.setdefault(group, {}).setdefault(field, []).append(value.strip())
        else:
            labels.append(value)

    for node, field in fields:
        target = node.get("refines")
        if target is not None and target not in audiences:
            continue  # A statement about a contributor or resource isn't the publication's readership.
        group = "#" + node.get("id") if field == "audience" and node.get("id") else target
        value = node.get("content") if node.tag in _META_TAGS and "property" not in node.attrib else node.text
        collect(field, node.get(opds._RDF_RESOURCE) or value, group)
        if field == "audience":
            # Keep bounds for distinct PeopleAudience descriptions independent.
            for child in node:
                if not isinstance(child.tag, str) or etree.QName(child).namespace not in opds._SCHEMA:
                    continue
                if etree.QName(child).localname in ("Audience", "PeopleAudience", "EducationalAudience"):
                    for detail in child:
                        if nested := _field(detail, prefixes):
                            collect(nested, detail.text, child)
                elif nested := _field(child, prefixes):
                    collect(nested, child.text, node)
    for age in bounds.values():
        bands.append(opds._suggested_age_band(opds._json_age_bound(age, "suggestedMinAge"),
                                              opds._json_age_bound(age, "suggestedMaxAge")))
    # An explicit wider age band also identifies a mixed edition, even alongside a child label.
    return False not in bands and opds._declared_readership(labels, bands) is True


def require_available_epub(stream):
    """Inspect the downloaded spool before even a temporary book directory is created."""
    try:
        with ZipFile(stream) as archive:
            _, root, _ = _package(archive)
            if _declares_low_age_readership(root):
                raise ValueError("该 EPUB 的出版元数据标明面向低龄读者，无法从在线书目导入")
    except (BadZipFile, NotImplementedError) as exc:
        raise ValueError("EPUB 压缩包损坏或压缩方式不受支持") from exc
    finally:
        stream.seek(0)
