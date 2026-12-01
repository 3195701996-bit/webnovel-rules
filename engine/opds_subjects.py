"""Controlled subject headings used by the reader and its offline catalog generator."""
import re

_CHILDREN_FORMS = {"children's stories", "children's fiction", "picture books for children"}
_JUVENILE_FORMS = {"juvenile fiction", "juvenile literature", "juvenile poetry", "juvenile drama"}
_RESEARCH_SUBDIVISIONS = {"history and criticism", "criticism and interpretation", "bibliography",
                          "study and teaching", "authorship", "publishing", "catalogs", "indexes",
                          "research", "book reviews", "selection and use"}
_MIXED_OR_OLDER_FORMS = {"juvenile and popular literature", "readers (secondary)", "young adult fiction",
                         "young adult literature"}
_DERIVATIVE_SUBDIVISIONS = {"adaptations", "film adaptations", "television adaptations", "dramatizations",
                            "parodies, imitations, etc.", "in literature", "in art", "in motion pictures",
                            "illustrations", "translations"}


def retained_subject(heading):
    parts = heading.casefold().strip().split(" -- ")
    return (not _MIXED_OR_OLDER_FORMS.isdisjoint(parts)
            or any(part.partition(" (")[0] in _RESEARCH_SUBDIVISIONS for part in parts[1:]))


def derivative_subject(heading):
    return any(part in _DERIVATIVE_SUBDIVISIONS or part.startswith("translations into ")
               for part in heading.casefold().strip().split(" -- ")[1:])


def explicit_children_form(heading):
    # The master CSV has no subfield codes. Accept the actual form and reviewed
    # geographic/period subdivisions. A topical or unrecognized suffix needs review.
    form, *qualifiers = heading.casefold().strip().split(" -- ")
    return form in _CHILDREN_FORMS and all(
        part in {"united states", "england", "history"} or re.fullmatch(r"\d+(?:st|nd|rd|th) century", part)
        for part in qualifiers)


def child_literary_form(heading):
    # Rich feeds historically filter a terminal LC juvenile subdivision. Alone it
    # cannot identify an exclusively low-age edition in PG's sparse rows.
    parts = heading.casefold().strip().split(" -- ")
    return explicit_children_form(heading) or (
        len(parts) > 1 and parts[-1] in _JUVENILE_FORMS
        and not retained_subject(heading) and not derivative_subject(heading))
