from datetime import date
from decimal import Decimal
from uuid import uuid4

from claim.models import Claim
from claim.test_helpers import create_test_claimitem, create_test_claimservice
from django.test import TestCase
from django_adx.builders.adx import ADXBuilder
from django_adx.serializers.adx import XMLFormatter
from dhis2_etl.services.adx.cubes import get_claim_cube
from dhis2_etl.services.adx_metadata import build_categories
from insuree.test_helpers import create_test_insuree
from location.test_helpers import create_test_health_facility
from medical.test_helpers import create_test_diagnosis


class ClaimAmountTests(TestCase):
    PERIOD = "2026-01-01/P1M"
    DATA_SET = "CLAIM_INVOICE_AMOUNTS"

    @classmethod
    def setUpTestData(cls):
        cls.facility = create_test_health_facility(code="ADX-AMT")
        cls.insuree = create_test_insuree()
        cls.diagnosis = create_test_diagnosis()

    def create_claim(self, **fields):
        return Claim.objects.create(
            **{
                "health_facility": self.facility,
                "insuree": self.insuree,
                "icd": self.diagnosis,
                "audit_user_id": -1,
                "code": str(uuid4()),
                "date_from": date(2026, 1, 1),
                "date_claimed": date(2026, 1, 1),
                "status": Claim.STATUS_ENTERED,
                "claimed": Decimal("100.25"),
                **fields,
            },
        )

    def get_amounts(self):
        mapping = get_claim_cube(self.PERIOD)
        cube = ADXBuilder(mapping).create_adx_cube(self.PERIOD, [self.facility])
        amounts = {}
        for group in cube.groups:
            if group.data_set != self.DATA_SET:
                continue
            [status] = group.aggregations
            self.assertEqual(status.label_name, "CLAIM_STATUS")
            for value in group.data_values:
                key = (value.data_element, status.label_value)
                self.assertNotIn(key, amounts)
                amounts[key] = Decimal(value.value)
        return amounts

    def test_header_amounts_sum_each_claim_once(self):
        claim = self.create_claim(status=Claim.STATUS_VALUATED)
        for _ in range(2):
            create_test_claimservice(claim)
            create_test_claimitem(claim)
        Claim.objects.filter(pk=claim.pk).update(
            claimed=Decimal("100.25"),
            approved=Decimal("76.00"),
            valuated=Decimal("81.50"),
        )
        self.create_claim(
            status=Claim.STATUS_VALUATED,
            claimed=Decimal("52.90"),
            valuated=Decimal("47.20"),
        )
        self.create_claim(status=Claim.STATUS_REJECTED, claimed=Decimal("28.30"))

        self.assertEqual(
            self.get_amounts(),
            {
                ("SUM_CLAIM_ASKED", "APPROVED"): Decimal("153.15"),
                ("SUM_CLAIM_VALUATED", "APPROVED"): Decimal("128.70"),
                ("SUM_CLAIM_ASKED", "REJECTED"): Decimal("28.30"),
            },
        )

    def test_claim_date_is_start_inclusive_and_end_exclusive(self):
        self.create_claim(date_from=date(2025, 12, 30))
        self.create_claim(date_claimed=date(2026, 1, 31), claimed=Decimal("10.75"))
        self.create_claim(date_claimed=date(2025, 12, 31))
        self.create_claim(date_claimed=date(2026, 2, 1))
        self.create_claim(validity_to=date(2026, 1, 10))
        self.create_claim(health_facility=create_test_health_facility(code="ADX-OTH"))
        self.assertEqual(
            self.get_amounts(),
            {
                ("SUM_CLAIM_ASKED", "ENTERED"): Decimal("111.00"),
            },
        )

    def test_missing_amounts_are_omitted_and_only_final_valuations_are_summed(self):
        self.create_claim(status=Claim.STATUS_CHECKED, valuated=Decimal("77.44"))
        self.create_claim(
            status=Claim.STATUS_VALUATED, claimed=None, approved=Decimal("74")
        )
        self.create_claim(
            status=Claim.STATUS_REJECTED, claimed=None, valuated=Decimal("30")
        )
        self.create_claim(
            status=Claim.STATUS_VALUATED, claimed=Decimal("0"), valuated=Decimal("0")
        )
        self.assertEqual(
            self.get_amounts(),
            {
                ("SUM_CLAIM_ASKED", "CHECKED"): Decimal("100.25"),
                ("SUM_CLAIM_ASKED", "APPROVED"): Decimal("0"),
                ("SUM_CLAIM_VALUATED", "APPROVED"): Decimal("0"),
            },
        )

    def test_claim_amounts_are_in_metadata_and_xml(self):
        self.create_claim(status=Claim.STATUS_REJECTED)
        mapping = get_claim_cube(self.PERIOD)
        _, _, _, elements, datasets = build_categories(mapping, [], {}, {}, [], [])
        invoice_dataset = next(
            dataset for dataset in datasets if dataset.code == self.DATA_SET
        )
        invoice_elements = {
            element.id
            for element in elements
            if element.code in ("SUM_CLAIM_ASKED", "SUM_CLAIM_VALUATED")
        }
        self.assertEqual(len(invoice_elements), 2)
        self.assertEqual(
            {entry.dataElement.id for entry in invoice_dataset.dataSetElements},
            invoice_elements,
        )
        cube = ADXBuilder(mapping).create_adx_cube(self.PERIOD, [self.facility])
        xml = XMLFormatter().format_adx(cube)
        group = xml.find(f"group[@dataSet='{self.DATA_SET}']")
        self.assertIsNotNone(group)
        self.assertEqual(group.attrib["ATT_CLAIM_STATUS"], "REJECTED")
        self.assertEqual(
            group.find("dataValue").attrib["dataElement"], "SUM_CLAIM_ASKED"
        )
