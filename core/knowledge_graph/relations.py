from enum import Enum


class Relation(str, Enum):
    BELONGS_TO    = "belongs_to"    # test_case → module; process → module
    TESTS         = "tests"         # test_case → process or requirement
    AFFECTED_BY   = "affected_by"   # test_case → change; module → change
    REQUIRES      = "requires"      # change → requirement; e2e → test_case
    TRIGGERS      = "triggers"      # change → regression risk area
    DEPRECATED_BY = "deprecated_by" # integration → change
    REPLACED_BY   = "replaced_by"   # feature → new feature
    PART_OF       = "part_of"       # process → e2e_scenario; test_case → e2e_scenario
    INTRODUCED_IN = "introduced_in" # change → release; ai_agent → release
    USES          = "uses"          # process → integration; test_case → ai_agent
    TRAINED_FROM  = "trained_from"  # kb_entry → test_case (few-shot source)
    PRECEDES      = "precedes"      # process → process (document-order sequence)
    EXECUTED      = "executed"      # execution_run → test_case (Phase 4)
    DERIVED_FROM  = "derived_from"  # requirement → document (with page/section in props)
    SPECIFIES     = "specifies"     # requirement → config_item
    MODIFIES      = "modifies"      # config_change → config_item
    VERIFIED_BY   = "verified_by"   # config_change → verification_check
    DEPENDS_ON    = "depends_on"    # process/config_item → integration
    RELATES_TO_PROCESS = "relates_to_process"  # change → process; INFERRED from
                                     # shared terminology (see producers/
                                     # release_relationships.py), not an
                                     # Oracle-stated fact — kept as its own
                                     # relation, distinct from AFFECTED_BY, so
                                     # a lower-confidence inferred edge is
                                     # never visually indistinguishable from a
                                     # directly-sourced one (portal_knowledge_
                                     # schema.md's explicit requirement)
