from django.db.models import F, Sum, Count, Max
from django.db.models.functions import Coalesce
from claim.models import Claim, ClaimItem, ClaimService
from contribution.models import Premium
from django_adx.models.adx.definition import ADXMappingDataValueDefinition
from dhis2_etl.services.adx.categories import (
    get_age_range_from_boundaries_categories,
    get_sex_categories,
    get_payment_state_categories,
    get_payment_status_categories,
    get_product_categories,
    get_claim_status_categories,
    get_claim_type_categories,
    get_claim_details_status_categories,
    get_main_icd_categories,
    get_claim_service_categories,
    get_policy_status_categories,
)
from dhis2_etl.services.adx.utils import (
    get_claim_details_period_filter,
    get_claim_period_filter,
    get_contribution_period_filter,
    get_period_last_day,
    get_policy_product_annotation,
    get_policy_status_annotation,
)
from insuree.models import Insuree


def get_location_insuree_number_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="NB_INSUREES",
        period_filter_func=None,
        dataset_from_orgunit_func=lambda loc: Insuree.objects.filter(
            *Insuree.filter_validity(validity=get_period_last_day(period)),
            family__location__parent=loc
        ).annotate(
            policy_status=get_policy_status_annotation(period, insuree_level=True),
            policy_product_code=get_policy_product_annotation(
                period, insuree_level=True
            ),
        ),
        aggregation_func=Count("id"),
        categories=[
            get_age_range_from_boundaries_categories(period),
            get_sex_categories(),
            get_policy_status_categories(),
            get_product_categories(period, code_field="policy_product_code"),
        ],
    )


def get_location_family_number_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="NB_FAMILY",
        period_filter_func=None,
        dataset_from_orgunit_func=lambda loc: Insuree.objects.filter(
            head=True,
            *Insuree.filter_validity(validity=get_period_last_day(period)),
            family__location__parent=loc
        ).annotate(
            policy_value_sum=Sum("family__policies__value"),
            policy_status=get_policy_status_annotation(period),
            policy_product_code=get_policy_product_annotation(period),
        ),
        aggregation_func=Count("id"),
        categories=[
            get_age_range_from_boundaries_categories(period),
            get_sex_categories(),
            get_payment_status_categories(period),
            get_payment_state_categories(),
            get_policy_status_categories(),
            get_product_categories(period, code_field="policy_product_code"),
        ],
    )


def get_location_contribution_sum_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="SUM_CONTRIBUTIONS",
        period_filter_func=get_contribution_period_filter,
        dataset_from_orgunit_func=lambda loc: Premium.objects.filter(
            *Premium.filter_validity(), policy__family__location__parent=loc
        ),
        aggregation_func=Sum("amount"),
        categories=[get_product_categories(period, prefix="policy__product__")],
    )


def get_hf_claim_number_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="NB_CLAIM",
        period_filter_func=get_claim_period_filter,
        dataset_from_orgunit_func=lambda hf: hf.claim_set.filter(
            *Claim.filter_validity()
        ).annotate(
            product_code=Coalesce(
                Max("services__policy__product__code"),
                Max("items__policy__product__code"),
            )
        ),
        aggregation_func=Count("id"),
        categories=[
            get_product_categories(period, prefix="product_"),
            get_claim_status_categories(),
            get_claim_type_categories(),
            get_sex_categories(prefix="insuree__"),
            get_age_range_from_boundaries_categories(period, prefix="insuree__"),
        ],
    )


def get_hf_claim_amount_dvs(claim_status):
    def filter_claim_date(qs, period):
        return qs.filter(
            date_claimed__gte=period.from_date.date(),
            date_claimed__lt=period.to_date.date(),
        )

    return [
        ADXMappingDataValueDefinition(
            data_element="SUM_CLAIM_ASKED",
            period_filter_func=filter_claim_date,
            dataset_from_orgunit_func=lambda hf: hf.claim_set.filter(
                *Claim.filter_validity(),
                claimed__isnull=False,
                status__in=(
                    Claim.STATUS_ENTERED,
                    Claim.STATUS_CHECKED,
                    Claim.STATUS_PROCESSED,
                    Claim.STATUS_VALUATED,
                    Claim.STATUS_REJECTED,
                ),
            ),
            aggregation_func=Sum("claimed"),
            categories=[claim_status],
        ),
        ADXMappingDataValueDefinition(
            data_element="SUM_CLAIM_VALUATED",
            period_filter_func=filter_claim_date,
            dataset_from_orgunit_func=lambda hf: hf.claim_set.filter(
                *Claim.filter_validity(),
                status=Claim.STATUS_VALUATED, valuated__isnull=False
            ),
            aggregation_func=Sum("valuated"),
            categories=[claim_status],
        ),
    ]


def get_hf_claim_item_number_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="NB_CLAIM_ITEM",
        period_filter_func=get_claim_details_period_filter,
        dataset_from_orgunit_func=lambda hf: ClaimItem.objects.filter(
            claim__health_facility=hf,
            *ClaimService.filter_validity(),
            *Claim.filter_validity(prefix="claim__")
        ).annotate(qty=Coalesce("qty_approved", "qty_provided")),
        aggregation_func=Sum("qty"),
        categories=[
            get_product_categories(period),
            get_claim_status_categories(prefix="claim__"),
            get_claim_details_status_categories(),
            get_claim_type_categories(prefix="claim__"),
            get_sex_categories(prefix="claim__insuree__"),
            get_age_range_from_boundaries_categories(period, prefix="claim__insuree__"),
        ],
    )


def get_hf_claim_service_number_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="NB_CLAIM_SERVICE",
        period_filter_func=get_claim_details_period_filter,
        dataset_from_orgunit_func=lambda hf: ClaimService.objects.filter(
            claim__health_facility=hf,
            *ClaimService.filter_validity(),
            qty_provided__gte=0,
            *Claim.filter_validity(prefix="claim__")
        ).annotate(qty=Coalesce("qty_approved", "qty_provided")),
        aggregation_func=Sum("qty"),
        categories=[
            get_product_categories(period),
            get_claim_status_categories(prefix="claim__"),
            get_claim_details_status_categories(),
            get_claim_type_categories(prefix="claim__"),
            get_sex_categories(prefix="claim__insuree__"),
            get_age_range_from_boundaries_categories(period, prefix="claim__insuree__"),
        ],
    )


def get_hf_claim_service_number_icd_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="NB_CLAIM_SERVICE_ICD",
        period_filter_func=get_claim_details_period_filter,
        dataset_from_orgunit_func=lambda hf: ClaimService.objects.filter(
            claim__health_facility=hf,
            *ClaimService.filter_validity(),
            qty_provided__gte=0.0,
            *Claim.filter_validity(prefix="claim__")
        ).annotate(qty=Coalesce("qty_approved", "qty_provided")),
        aggregation_func=Sum("qty"),
        categories=[
            get_product_categories(period),
            get_claim_status_categories(prefix="claim__"),
            get_claim_details_status_categories(),
            get_main_icd_categories(period, prefix="claim__"),
        ],
    )


def get_hf_claim_services_valuated_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="SUM_VALUATED_SERVICE",
        period_filter_func=get_claim_details_period_filter,
        dataset_from_orgunit_func=lambda hf: ClaimService.objects.filter(
            claim__health_facility=hf,
            *ClaimService.filter_validity(),
            price_asked__gte=0.0,
            qty_provided__gte=0,
            *Claim.filter_validity(prefix="claim__"),
            claim__date_processed__isnull=True
        ),
        aggregation_func=Sum("price_valuated"),
        categories=[
            get_product_categories(period),
            get_claim_status_categories(prefix="claim__"),
            get_claim_details_status_categories(),
            get_claim_type_categories(prefix="claim__"),
            get_sex_categories(prefix="claim__insuree__"),
            get_age_range_from_boundaries_categories(period, prefix="claim__insuree__"),
            # get_main_icd_categories(period, prefix='claim__')
        ],
    )


def get_hf_claim_service_asked_dv(period):
    return ADXMappingDataValueDefinition(
        data_element="SUM_ASKED_SERVICE",
        period_filter_func=get_claim_details_period_filter,
        dataset_from_orgunit_func=lambda hf: ClaimService.objects.filter(
            claim__health_facility=hf,
            *ClaimService.filter_validity(),
            price_asked__gte=0.0,
            *Claim.filter_validity(prefix="claim__"),
            qty_provided__gte=0
        ).annotate(full_price=F("price_asked") * F("qty_provided")),
        aggregation_func=Sum("full_price"),
        categories=[
            get_product_categories(period),
            get_claim_status_categories(prefix="claim__"),
            get_claim_service_categories(),
            get_sex_categories(prefix="claim__insuree__"),
            get_age_range_from_boundaries_categories(period, prefix="claim__insuree__"),
            # get_main_icd_categories(period, prefix='claim__')
        ],
    )
