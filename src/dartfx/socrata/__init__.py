# SPDX-FileCopyrightText: 2024-present kulnor <pascal.heus@gmail.com>
#
# SPDX-License-Identifier: MIT

from .cdif import CdifGenerator  # noqa: F401
from .cli import app  # noqa: F401
from .custom_fields import (  # noqa: F401
    ConceptMapping,
    ConceptScheme,
    CustomFieldSpec,
    FairConcept,
    ServerCustomFieldsProfile,
    SkosMappingRelation,
    load_concept_scheme,
    load_server_profile,
    scan_known_servers,
    scan_server_custom_fields,
)
from .dcat import DcatGenerator, DcatProfile  # noqa: F401
from .socrata import (  # noqa: F401
    SERVERS,
    SocrataApiError,
    SocrataDataset,
    SocrataServer,
    SocrataVariable,
    get_known_servers,
    load_bundled_servers_yaml,
)

__all__ = [
    "CdifGenerator",
    "ConceptMapping",
    "ConceptScheme",
    "CustomFieldSpec",
    "DcatGenerator",
    "DcatProfile",
    "FairConcept",
    "SERVERS",
    "ServerCustomFieldsProfile",
    "SkosMappingRelation",
    "SocrataApiError",
    "SocrataDataset",
    "SocrataServer",
    "SocrataVariable",
    "app",
    "get_known_servers",
    "load_bundled_servers_yaml",
    "load_concept_scheme",
    "load_server_profile",
    "scan_known_servers",
    "scan_server_custom_fields",
]
