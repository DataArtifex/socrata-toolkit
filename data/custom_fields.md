# Socrata Custom Fields Inventory & FAIR Concept Crosswalk

> **ConceptScheme**: `socrata-fair-concepts` (v0.1.0)
> **Per-Server Profiles**: [`data/servers/`](servers/)

## Summary

- **Servers Scanned**: 62
- **Reachable Servers**: 62
- **Servers Using Custom Fields**: 57
- **Total Discovered Custom Fields**: 551
- **Heuristically Mapped to FAIR Concepts**: 370 (67.2%)

## FAIR Concept Coverage

| Concept ID | Preferred Label | Servers | DCAT | CDIF | Croissant | DDI |
|---|---|---:|---|---|---|---|
| `license` | License | 6 | `dct:license` | `schema:license` | `license` | `stdyDscr/dataAccs/useStmt/conditions` |
| `access_rights` | Access Rights | 6 | `dct:accessRights / dcat-us:accessRestriction` | `schema:conditionsOfAccess` | `-` | `stdyDscr/dataAccs/useStmt` |
| `rights_statement` | Rights Statement | 7 | `dct:rights` | `schema:conditionsOfAccess` | `-` | `stdyDscr/dataAccs/useStmt/disclaimer` |
| `update_frequency` | Update Frequency | 40 | `dct:accrualPeriodicity` | `schema:publishingPrinciples` | `-` | `stdyDscr/method/dataColl/frequenc` |
| `data_change_frequency` | Data Change Frequency | 5 | `dct:accrualPeriodicity` | `schema:publishingPrinciples` | `-` | `stdyDscr/method/dataColl/frequenc` |
| `contact_name` | Contact Name | 20 | `dcat:contactPoint` | `schema:contributor` | `-` | `stdyDscr/citation/rspStmt/contact` |
| `contact_email` | Contact Email | 14 | `dcat:contactPoint` | `schema:contributor` | `-` | `stdyDscr/citation/rspStmt/contact` |
| `publisher_unit` | Publisher Unit / Agency | 39 | `dct:publisher / dct:creator` | `schema:creator / schema:contributor` | `creator` | `stdyDscr/citation/prodStmt/producer` |
| `bureau_code` | Bureau Code | 7 | `dcat-us:bureauCode` | `schema:identifier` | `-` | `stdyDscr/citation/prodStmt/producer` |
| `program_code` | Program Code | 7 | `dcat-us:programCode` | `schema:identifier` | `-` | `stdyDscr/citation/prodStmt/producer` |
| `temporal_coverage` | Temporal Coverage | 16 | `dct:temporal` | `schema:temporalCoverage` | `-` | `stdyDscr/stdyInfo/sumDscr/timePrd` |
| `spatial_coverage` | Spatial Coverage | 17 | `dct:spatial` | `schema:spatialCoverage` | `-` | `stdyDscr/stdyInfo/sumDscr/geogCover` |
| `geographic_unit` | Geographic Unit | 13 | `dct:spatial` | `schema:spatialCoverage` | `-` | `stdyDscr/stdyInfo/sumDscr/geogUnit` |
| `date_issued` | Date Issued / Made Public | 4 | `dct:issued` | `schema:datePublished` | `date_published` | `stdyDscr/citation/distStmt/distDate` |
| `language` | Language | 7 | `dct:language` | `schema:inLanguage` | `-` | `xml:lang` |
| `program_url` | Program URL / Homepage | 7 | `foaf:page` | `schema:relatedLink` | `-` | `stdyDscr/othrStdyMat` |
| `documentation_url` | Documentation URL | 11 | `foaf:page / dct:conformsTo` | `schema:relatedLink` | `-` | `docDscr` |
| `methodology` | Methodology / Data Collection | 9 | `dct:provenance` | `schema:measurementTechnique` | `-` | `stdyDscr/method/dataColl` |
| `alternate_identifier` | Alternate Identifier | 2 | `dct:identifier` | `schema:sameAs` | `-` | `stdyDscr/citation/titlStmt/IDNo` |
| `collection` | Collection / Is Part Of | 6 | `dct:isPartOf` | `schema:isPartOf` | `-` | `stdyDscr/citation/serStmt` |
| `contact_phone` | Contact Phone | 3 | `dcat:contactPoint` | `schema:contactPoint` | `-` | `stdyDscr/citation/rspStmt/contact` |
| `notes` | Notes / Additional Metadata | 10 | `-` | `schema:comment` | `-` | `stdyDscr/notes` |

## Per-Server Summary

| Hostname | Status | Sampled | Custom Fields | Mapped | Profile |
|---|---|---:|---:|---:|---|
| `analisi.transparenciacatalunya.cat` | OK | 100 | 13 | 4 | [analisi.transparenciacatalunya.cat.yaml](servers/analisi.transparenciacatalunya.cat.yaml) |
| `bythenumbers.sco.ca.gov` | OK | 100 | 0 | 0 | [bythenumbers.sco.ca.gov.yaml](servers/bythenumbers.sco.ca.gov.yaml) |
| `controllerdata.lacity.org` | OK | 87 | 5 | 5 | [controllerdata.lacity.org.yaml](servers/controllerdata.lacity.org.yaml) |
| `data.act.gov.au` | OK | 100 | 12 | 9 | [data.act.gov.au.yaml](servers/data.act.gov.au.yaml) |
| `data.austintexas.gov` | OK | 100 | 9 | 5 | [data.austintexas.gov.yaml](servers/data.austintexas.gov.yaml) |
| `data.bayareametro.gov` | OK | 100 | 5 | 3 | [data.bayareametro.gov.yaml](servers/data.bayareametro.gov.yaml) |
| `data.brla.gov` | OK | 100 | 3 | 3 | [data.brla.gov.yaml](servers/data.brla.gov.yaml) |
| `data.bts.gov` | OK | 100 | 9 | 9 | [data.bts.gov.yaml](servers/data.bts.gov.yaml) |
| `data.calgary.ca` | OK | 100 | 16 | 11 | [data.calgary.ca.yaml](servers/data.calgary.ca.yaml) |
| `data.cambridgema.gov` | OK | 100 | 5 | 2 | [data.cambridgema.gov.yaml](servers/data.cambridgema.gov.yaml) |
| `data.cdc.gov` | OK | 100 | 43 | 39 | [data.cdc.gov.yaml](servers/data.cdc.gov.yaml) |
| `data.cincinnati-oh.gov` | OK | 82 | 0 | 0 | [data.cincinnati-oh.gov.yaml](servers/data.cincinnati-oh.gov.yaml) |
| `data.cityofberkeley.info` | OK | 44 | 1 | 0 | [data.cityofberkeley.info.yaml](servers/data.cityofberkeley.info.yaml) |
| `data.cityofchicago.org` | OK | 100 | 4 | 3 | [data.cityofchicago.org.yaml](servers/data.cityofchicago.org.yaml) |
| `data.cityofnewyork.us` | OK | 100 | 9 | 6 | [data.cityofnewyork.us.yaml](servers/data.cityofnewyork.us.yaml) |
| `data.colorado.gov` | OK | 100 | 36 | 20 | [data.colorado.gov.yaml](servers/data.colorado.gov.yaml) |
| `data.ct.gov` | OK | 100 | 7 | 5 | [data.ct.gov.yaml](servers/data.ct.gov.yaml) |
| `data.delaware.gov` | OK | 100 | 6 | 4 | [data.delaware.gov.yaml](servers/data.delaware.gov.yaml) |
| `data.edmonton.ca` | OK | 100 | 17 | 2 | [data.edmonton.ca.yaml](servers/data.edmonton.ca.yaml) |
| `data.energystar.gov` | OK | 53 | 6 | 6 | [data.energystar.gov.yaml](servers/data.energystar.gov.yaml) |
| `data.honolulu.gov` | OK | 72 | 3 | 2 | [data.honolulu.gov.yaml](servers/data.honolulu.gov.yaml) |
| `data.illinois.gov` | OK | 100 | 3 | 3 | [data.illinois.gov.yaml](servers/data.illinois.gov.yaml) |
| `data.kcmo.org` | OK | 100 | 2 | 1 | [data.kcmo.org.yaml](servers/data.kcmo.org.yaml) |
| `data.kingcounty.gov` | OK | 100 | 5 | 1 | [data.kingcounty.gov.yaml](servers/data.kingcounty.gov.yaml) |
| `data.lacity.org` | OK | 100 | 11 | 9 | [data.lacity.org.yaml](servers/data.lacity.org.yaml) |
| `data.marincounty.gov` | OK | 40 | 12 | 9 | [data.marincounty.gov.yaml](servers/data.marincounty.gov.yaml) |
| `data.michigan.gov` | OK | 100 | 0 | 0 | [data.michigan.gov.yaml](servers/data.michigan.gov.yaml) |
| `data.mo.gov` | OK | 100 | 2 | 1 | [data.mo.gov.yaml](servers/data.mo.gov.yaml) |
| `data.montgomerycountymd.gov` | OK | 100 | 2 | 2 | [data.montgomerycountymd.gov.yaml](servers/data.montgomerycountymd.gov.yaml) |
| `data.nj.gov` | OK | 100 | 16 | 11 | [data.nj.gov.yaml](servers/data.nj.gov.yaml) |
| `data.nola.gov` | OK | 100 | 7 | 6 | [data.nola.gov.yaml](servers/data.nola.gov.yaml) |
| `data.norfolk.gov` | OK | 100 | 2 | 1 | [data.norfolk.gov.yaml](servers/data.norfolk.gov.yaml) |
| `data.novascotia.ca` | OK | 100 | 8 | 5 | [data.novascotia.ca.yaml](servers/data.novascotia.ca.yaml) |
| `data.ny.gov` | OK | 100 | 27 | 21 | [data.ny.gov.yaml](servers/data.ny.gov.yaml) |
| `data.oaklandca.gov` | OK | 100 | 2 | 2 | [data.oaklandca.gov.yaml](servers/data.oaklandca.gov.yaml) |
| `data.oregon.gov` | OK | 100 | 11 | 9 | [data.oregon.gov.yaml](servers/data.oregon.gov.yaml) |
| `data.pa.gov` | OK | 100 | 3 | 1 | [data.pa.gov.yaml](servers/data.pa.gov.yaml) |
| `data.providenceri.gov` | OK | 100 | 2 | 2 | [data.providenceri.gov.yaml](servers/data.providenceri.gov.yaml) |
| `data.ramseycounty.us` | OK | 100 | 15 | 12 | [data.ramseycounty.us.yaml](servers/data.ramseycounty.us.yaml) |
| `data.richmondgov.com` | OK | 31 | 1 | 0 | [data.richmondgov.com.yaml](servers/data.richmondgov.com.yaml) |
| `data.sccgov.org` | OK | 100 | 0 | 0 | [data.sccgov.org.yaml](servers/data.sccgov.org.yaml) |
| `data.seattle.gov` | OK | 100 | 5 | 4 | [data.seattle.gov.yaml](servers/data.seattle.gov.yaml) |
| `data.sf.gov` | OK | 100 | 8 | 6 | [data.sf.gov.yaml](servers/data.sf.gov.yaml) |
| `data.smcgov.org` | OK | 100 | 8 | 3 | [data.smcgov.org.yaml](servers/data.smcgov.org.yaml) |
| `data.somervillema.gov` | OK | 35 | 1 | 1 | [data.somervillema.gov.yaml](servers/data.somervillema.gov.yaml) |
| `data.texas.gov` | OK | 100 | 6 | 3 | [data.texas.gov.yaml](servers/data.texas.gov.yaml) |
| `data.transportation.gov` | OK | 100 | 25 | 19 | [data.transportation.gov.yaml](servers/data.transportation.gov.yaml) |
| `data.va.gov` | OK | 100 | 35 | 34 | [data.va.gov.yaml](servers/data.va.gov.yaml) |
| `data.vermont.gov` | OK | 100 | 1 | 0 | [data.vermont.gov.yaml](servers/data.vermont.gov.yaml) |
| `data.wa.gov` | OK | 100 | 16 | 2 | [data.wa.gov.yaml](servers/data.wa.gov.yaml) |
| `data.waterpointdata.org` | OK | 15 | 0 | 0 | [data.waterpointdata.org.yaml](servers/data.waterpointdata.org.yaml) |
| `data.winnipeg.ca` | OK | 100 | 5 | 2 | [data.winnipeg.ca.yaml](servers/data.winnipeg.ca.yaml) |
| `datacatalog.cookcountyil.gov` | OK | 100 | 17 | 12 | [datacatalog.cookcountyil.gov.yaml](servers/datacatalog.cookcountyil.gov.yaml) |
| `datadiscovery.nlm.nih.gov` | OK | 25 | 9 | 6 | [datadiscovery.nlm.nih.gov.yaml](servers/datadiscovery.nlm.nih.gov.yaml) |
| `datos.gov.co` | OK | 100 | 11 | 3 | [datos.gov.co.yaml](servers/datos.gov.co.yaml) |
| `gnb.socrata.com` | OK | 100 | 2 | 1 | [gnb.socrata.com.yaml](servers/gnb.socrata.com.yaml) |
| `health.data.ny.gov` | OK | 100 | 27 | 21 | [health.data.ny.gov.yaml](servers/health.data.ny.gov.yaml) |
| `open.piercecountywa.gov` | OK | 100 | 7 | 3 | [open.piercecountywa.gov.yaml](servers/open.piercecountywa.gov.yaml) |
| `opendata.fcc.gov` | OK | 56 | 4 | 3 | [opendata.fcc.gov.yaml](servers/opendata.fcc.gov.yaml) |
| `opendata.howardcountymd.gov` | OK | 100 | 4 | 3 | [opendata.howardcountymd.gov.yaml](servers/opendata.howardcountymd.gov.yaml) |
| `opendata.maryland.gov` | OK | 100 | 12 | 8 | [opendata.maryland.gov.yaml](servers/opendata.maryland.gov.yaml) |
| `www.dallasopendata.com` | OK | 100 | 8 | 2 | [www.dallasopendata.com.yaml](servers/www.dallasopendata.com.yaml) |

## Top Unmapped Custom Fields Across Portals

| Section | Field | Portals |
|---|---|---:|
| Data Updates | Total Records At Initial Publish | 2 |
| Dataset Category | Category Tile | 2 |
| Dataset Summary | Units | 2 |
| Local Data | County Filter | 2 |
| Local Data | County_Column | 2 |
| Local Data | Municipality Filter | 2 |
| Local Data | Municipality_Column | 2 |
| Source Information | Original Format | 2 |
| Transparency App | Application | 2 |
| Update | Automation | 2 |
| Actors | Tipus actor | 1 |
| Additional Information | IsEsriImport | 1 |
| Additional Information | Official Data | 1 |
| Additional Information | Scope | 1 |
| Additional Metadata | Contributor | 1 |
| Additional Metadata | Update Interface | 1 |
| Administration | Job Scheduling | 1 |
| Asset Details | Asset End Date | 1 |
| Asset Details | Asset Start Date | 1 |
| Automated Dataset | Yes | 1 |
| Automated? | Automated? | 1 |
| Automation | Automated? | 1 |
| COVID-19 | Topic | 1 |
| Citywide Strategic Plan | Strategic Priority | 1 |
| Civic Innovation | Problem Statements Related to this Data | 1 |
| Common Core | Additional Filters | 1 |
| Common Core | Contact Point | 1 |
| Common Core | Data Standard | 1 |
| Common Core | IsQualityData | 1 |
| Common Core | Primary IT Investment UII | 1 |
| Common Core | Special Categories | 1 |
| Common Core 3 | CUI Banner Marking | 1 |
| Common Core 3 | CUI Restriction | 1 |
| Common Core 3 | Designation Indicator | 1 |
| Common Core 3 | Theme | 1 |
| Common Core Extensions | analysisUnit | 1 |
| Common Core Extensions | categoryDesignation | 1 |
| Contributing Agency | Directorate | 1 |
| Contributing Agency Information | Citation | 1 |
| Custom Metadata Fields | Automated Updates | 1 |
