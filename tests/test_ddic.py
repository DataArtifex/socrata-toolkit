import os
from typing import Any

import pytest
from lxml import etree as ET

from dartfx.utils import xml as safe_xml


@pytest.fixture
def ddi_schema(tests_dir):
    xml_schema_doc = ET.parse(os.path.join(tests_dir, "ddi_2_5_1/schemas", "codebook.xsd"))
    xml_schema = ET.XMLSchema(xml_schema_doc)
    return xml_schema


def test_sfo_311_ddi_codebook(sfo_server, sfo_dataset_311, ddi_schema, tmp_path):
    xml_str = sfo_dataset_311.get_ddi_codebook()
    assert xml_str
    # save to tmp_path (pretty printed)
    with open(tmp_path / "sfo_311.ddic.xml", "w") as f:
        f.write(safe_xml.pretty_xml(safe_xml.fromstring(xml_str)))
    # validate codebook
    xml_doc = ET.fromstring(xml_str)
    ddi_schema.assertValid(xml_doc)

    # Content verification using XPath
    ns = {"d": "ddi:codebook:2_5"}

    # Verify title is present
    titles = xml_doc.xpath("//d:titlStmt/d:titl/text()", namespaces=ns)
    assert isinstance(titles, list)
    assert len(titles) > 0, "No title found in DDI codebook"
    assert sfo_dataset_311.name in titles, f"Expected title '{sfo_dataset_311.name}' not found"

    # Verify IDNo is correct
    idnos = xml_doc.xpath("//d:titlStmt/d:IDNo/text()", namespaces=ns)
    assert isinstance(idnos, list)
    expected_id = f"{sfo_server.host}-{sfo_dataset_311.id}"
    assert expected_id in idnos, f"Expected ID '{expected_id}' not found"

    # Verify variables are present
    vars_list: list[Any] = xml_doc.xpath("//d:dataDscr/d:var", namespaces=ns)  # type: ignore[assignment]
    assert len(vars_list) > 0, "No variables found in DDI codebook"

    # Verify at least one variable has correct attributes
    var_names = [v.get("name") for v in vars_list]
    assert len(var_names) > 0, "No variable names found"
    # Check that first visible variable is included
    first_var = next((v for v in sfo_dataset_311.variables if not v.is_hidden), None)
    if first_var:
        assert first_var.name in var_names, f"Expected variable '{first_var.name}' not found"


def test_ddi_rejects_non_tabular_asset(sfo_server) -> None:
    from dartfx.socrata import SocrataDataset

    sfo_server.memory_cache["file-ddi"] = {
        "id": "file-ddi",
        "assetType": "file",
        "name": "Uploaded XML",
        "blobFilename": "export.xml",
        "blobMimeType": "application/xml",
    }
    ds = SocrataDataset(server=sfo_server, id="file-ddi")
    with pytest.raises(ValueError, match="tabular dataset"):
        ds.get_ddi_codebook()


def test_ddi_codebook_rejects_non_tabular_asset(sfo_server):
    from dartfx.socrata import SocrataDataset

    sfo_server.memory_cache["non-tab-ddi"] = {
        "id": "non-tab-ddi",
        "assetType": "href",
        "name": "External Link",
    }
    ds = SocrataDataset(server=sfo_server, id="non-tab-ddi")
    with pytest.raises(ValueError, match="tabular dataset"):
        ds.get_ddi_codebook()
