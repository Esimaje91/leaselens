"""The key terms extracted from every lease, and how each is looked for.

Each field is extracted by its own small request: hybrid search with ``query`` finds the relevant
clauses, then the model reads only those (ADR 0008). The query is written for retrieval (the
lease's likely vocabulary), the guidance for the model.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FieldSpec:
    key: str
    label: str
    query: str
    guidance: str


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "parties",
        "Parties",
        "agreement between landlord and tenant parties names",
        "The names of the landlord (or management company) and the tenant(s).",
    ),
    FieldSpec(
        "property_address",
        "Property address",
        "dwelling unit located at address apartment premises",
        "The address of the rented unit, including the state if the lease gives it.",
    ),
    FieldSpec(
        "lease_term",
        "Lease term",
        "term of lease beginning commencing ending date one year",
        "When the lease starts and ends, or how long it lasts.",
    ),
    FieldSpec(
        "renewal",
        "Renewal",
        "renewal automatically renewed month-to-month expiration successive terms",
        "Whether and how the lease renews when the term ends, and any notice needed to stop it.",
    ),
    FieldSpec(
        "rent",
        "Rent",
        "rent amount per month due date payable payment",
        "The rent amount, when it is due, and how or where to pay it.",
    ),
    FieldSpec(
        "late_fees",
        "Late and returned-payment fees",
        "late payment fee grace period returned check charge",
        "Fees for paying late or for returned/bounced payments, and any grace period.",
    ),
    FieldSpec(
        "security_deposit",
        "Security deposit",
        "security deposit amount refund return deductions damage",
        "The deposit amount, when and how it is returned, and what may be deducted.",
    ),
    FieldSpec(
        "utilities",
        "Utilities",
        "utilities electricity gas water heat paid by tenant landlord",
        "Which utilities the tenant pays and which the landlord pays or includes in rent.",
    ),
    FieldSpec(
        "pets",
        "Pets",
        "pets animals dogs cats permission pet rules",
        "Whether pets are allowed, and any conditions, fees or rules.",
    ),
    FieldSpec(
        "landlord_entry",
        "Landlord entry",
        "landlord enter the unit access inspection notice",
        "When the landlord may enter the unit, and what notice they must give.",
    ),
    FieldSpec(
        "maintenance",
        "Maintenance and repairs",
        "maintenance repairs damage landlord agrees tenant agrees keep clean",
        "Who is responsible for maintenance and repairs, and the tenant's duties.",
    ),
    FieldSpec(
        "ending_the_lease",
        "Ending the lease",
        "terminate termination notice move out written notice days",
        "How the tenant can end the lease (notice needed) and the grounds on which the landlord "
        "can end it.",
    ),
    FieldSpec(
        "subletting",
        "Subletting and occupants",
        "sublet assign lease occupants roomers lodgers reside guests",
        "Whether the tenant may sublet or assign the lease, and who else may live in the unit.",
    ),
)
