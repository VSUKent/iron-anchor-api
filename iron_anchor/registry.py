from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class TableSpec:
    table: str
    uuid_column: str
    read_columns: tuple[str, ...]
    insert_columns: tuple[str, ...]
    update_columns: tuple[str, ...]
    parents: Mapping[str, str]
    read_policy: str
    write_policy: str
    required_on_insert: tuple[str, ...] = ()
    server_insert: Mapping[str, str] = None
    server_update: Mapping[str, str] = None
    feature_insert_columns: tuple[str, ...] = ()
    feature_update_columns: tuple[str, ...] = ()
    feature_write_policy: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "server_insert", self.server_insert or {})
        object.__setattr__(self, "server_update", self.server_update or {})


# This is the sole API table/access registry. Keep columns aligned with the latest
# checked-in SQL snapshot; identity `id` is intentionally never exposed or synced.
TABLES: dict[str, TableSpec] = {
    "profiles": TableSpec("profiles", "profile_uuid",
        ("profile_uuid", "user_uuid", "display_name", "avatar_url", "created_by", "created_at", "updated_at", "archived_at"),
        ("profile_uuid", "display_name", "avatar_url", "created_at", "updated_at", "archived_at"),
        ("display_name", "avatar_url", "updated_at", "archived_at"), {}, "own", "own",
        ("profile_uuid",), {"user_uuid": "actor", "created_by": "actor"}),
    "user_roles": TableSpec("user_roles", "user_role_uuid",
        ("user_role_uuid", "user_uuid", "role", "created_by", "created_at", "updated_at", "archived_at"),
        (), (), {}, "own_or_admin", "system_admin"),
    "barangays": TableSpec("barangays", "barangay_uuid",
        ("barangay_uuid", "name", "slug", "is_active", "created_by", "created_at", "updated_at", "archived_at"),
        ("barangay_uuid", "name", "slug", "is_active", "created_at", "updated_at", "archived_at"),
        ("name", "slug", "is_active", "updated_at", "archived_at"), {}, "active_or_admin", "admin",
        ("barangay_uuid", "name", "slug"), {"created_by": "actor"}),
    "land_types": TableSpec("land_types", "land_type_uuid",
        ("land_type_uuid", "name", "slug", "is_active", "created_by", "created_at", "updated_at", "archived_at"),
        ("land_type_uuid", "name", "slug", "is_active", "created_at", "updated_at", "archived_at"),
        ("name", "slug", "is_active", "updated_at", "archived_at"), {}, "active_or_admin", "admin",
        ("land_type_uuid", "name", "slug"), {"created_by": "actor"}),
    "listings": TableSpec("listings", "listing_uuid",
        ("listing_uuid", "owner_uuid", "barangay_uuid", "land_type_uuid", "title", "transaction_type", "price", "price_period", "area_value", "area_unit", "public_latitude", "public_longitude", "status", "published_at", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_uuid", "barangay_uuid", "land_type_uuid", "title", "transaction_type", "price", "price_period", "area_value", "area_unit", "public_latitude", "public_longitude", "status", "created_at", "updated_at", "archived_at"),
        ("barangay_uuid", "land_type_uuid", "title", "transaction_type", "price", "price_period", "area_value", "area_unit", "public_latitude", "public_longitude", "status", "updated_at", "archived_at"),
        {"barangay_uuid": "barangays", "land_type_uuid": "land_types"}, "listing_public_owner", "owner",
        ("listing_uuid",), {"owner_uuid": "actor", "created_by": "actor"}),
    "listing_private_details": TableSpec("listing_private_details", "listing_private_details_uuid",
        ("listing_private_details_uuid", "listing_uuid", "description", "road_access", "water_source", "has_electricity", "terrain", "crops_or_trees", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_private_details_uuid", "listing_uuid", "description", "road_access", "water_source", "has_electricity", "terrain", "crops_or_trees", "created_at", "updated_at", "archived_at"),
        ("listing_uuid", "description", "road_access", "water_source", "has_electricity", "terrain", "crops_or_trees", "updated_at", "archived_at"),
        {"listing_uuid": "listings"}, "listing_member", "listing_owner_or_moderator", ("listing_private_details_uuid", "listing_uuid"), {"created_by": "actor"}),
    "listing_locations": TableSpec("listing_locations", "listing_location_uuid",
        ("listing_location_uuid", "listing_uuid", "exact_latitude", "exact_longitude", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_location_uuid", "listing_uuid", "exact_latitude", "exact_longitude", "created_at", "updated_at", "archived_at"),
        ("listing_uuid", "exact_latitude", "exact_longitude", "updated_at", "archived_at"),
        {"listing_uuid": "listings"}, "listing_member", "listing_owner_or_moderator", ("listing_location_uuid", "listing_uuid", "exact_latitude", "exact_longitude"), {"created_by": "actor"}),
    "listing_photos": TableSpec("listing_photos", "listing_photo_uuid",
        ("listing_photo_uuid", "listing_uuid", "storage_path", "caption", "display_order", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_photo_uuid", "listing_uuid", "storage_path", "caption", "display_order", "created_at", "updated_at", "archived_at"),
        ("listing_uuid", "storage_path", "caption", "display_order", "updated_at", "archived_at"),
        {"listing_uuid": "listings"}, "listing_member", "listing_owner_or_moderator", ("listing_photo_uuid", "listing_uuid", "storage_path"), {"created_by": "actor"}),
    "listing_documents": TableSpec("listing_documents", "listing_document_uuid",
        ("listing_document_uuid", "listing_uuid", "submitted_by_uuid", "document_type", "storage_path", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_document_uuid", "listing_uuid", "document_type", "storage_path", "created_at", "updated_at", "archived_at"),
        ("updated_at", "archived_at"),
        {"listing_uuid": "listings"}, "document_owner_or_moderator", "document_owner_or_moderator", ("listing_document_uuid", "listing_uuid", "document_type", "storage_path"), {"submitted_by_uuid": "actor", "created_by": "actor"}),
    "listing_verifications": TableSpec("listing_verifications", "listing_verification_uuid",
        ("listing_verification_uuid", "listing_uuid", "status", "reviewed_by_uuid", "reviewed_at", "moderator_note", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_verification_uuid", "listing_uuid", "status", "moderator_note", "created_at", "updated_at", "archived_at"),
        ("status", "moderator_note", "updated_at", "archived_at"),
        {"listing_uuid": "listings"}, "listing_member", "moderator", ("listing_verification_uuid", "listing_uuid", "status"), {"created_by": "actor"}, {"reviewed_by_uuid": "actor", "reviewed_at": "now_if_reviewed"}),
    "favorites": TableSpec("favorites", "favorite_uuid",
        ("favorite_uuid", "user_uuid", "listing_uuid", "created_by", "created_at", "updated_at", "archived_at"),
        ("favorite_uuid", "listing_uuid", "created_at", "updated_at", "archived_at"),
        ("updated_at", "archived_at"), {"listing_uuid": "listings"}, "own", "own",
        ("favorite_uuid", "listing_uuid"), {"user_uuid": "actor", "created_by": "actor"}),
    "barangay_alerts": TableSpec("barangay_alerts", "barangay_alert_uuid",
        ("barangay_alert_uuid", "user_uuid", "barangay_uuid", "is_enabled", "created_by", "created_at", "updated_at", "archived_at"),
        ("barangay_alert_uuid", "barangay_uuid", "is_enabled", "created_at", "updated_at", "archived_at"),
        ("barangay_uuid", "is_enabled", "updated_at", "archived_at"), {"barangay_uuid": "barangays"}, "own", "own",
        ("barangay_alert_uuid", "barangay_uuid"), {"user_uuid": "actor", "created_by": "actor"}),
    "inquiries": TableSpec("inquiries", "inquiry_uuid",
        ("inquiry_uuid", "listing_uuid", "sender_uuid", "recipient_uuid", "status", "created_by", "created_at", "updated_at", "archived_at"),
        ("inquiry_uuid", "listing_uuid", "created_at", "updated_at", "archived_at"),
        ("status", "updated_at", "archived_at"), {"listing_uuid": "listings"}, "participants", "participants",
        ("inquiry_uuid", "listing_uuid"), {"sender_uuid": "actor", "recipient_uuid": "from_listing_owner", "status": "open", "created_by": "actor"}),
    "inquiry_messages": TableSpec("inquiry_messages", "inquiry_message_uuid",
        ("inquiry_message_uuid", "inquiry_uuid", "sender_uuid", "body", "created_by", "created_at", "updated_at", "archived_at"),
        ("inquiry_message_uuid", "inquiry_uuid", "body", "created_at", "updated_at", "archived_at"),
        (), {"inquiry_uuid": "inquiries"}, "message_participants", "open_participant",
        ("inquiry_message_uuid", "inquiry_uuid", "body"), {"sender_uuid": "actor", "created_by": "actor"}),
    "listing_reports": TableSpec("listing_reports", "listing_report_uuid",
        ("listing_report_uuid", "listing_uuid", "reporter_uuid", "reason", "description", "status", "reviewed_by_uuid", "reviewed_at", "resolution_note", "created_by", "created_at", "updated_at", "archived_at"),
        ("listing_report_uuid", "listing_uuid", "reason", "description", "created_at", "updated_at", "archived_at"),
        (), {"listing_uuid": "listings"}, "reporter_or_moderator", "reporter",
        ("listing_report_uuid", "listing_uuid", "reason"), {"reporter_uuid": "actor", "status": "open", "created_by": "actor"}),
    "moderation_actions": TableSpec("moderation_actions", "moderation_action_uuid",
        ("moderation_action_uuid", "listing_uuid", "listing_report_uuid", "moderator_uuid", "action", "note", "created_by", "created_at", "updated_at", "archived_at"),
        (), (), {"listing_uuid": "listings", "listing_report_uuid": "listing_reports"}, "moderator", "moderator"),
    "system_settings": TableSpec("system_settings", "system_setting_uuid",
        ("system_setting_uuid", "setting_key", "setting_value", "updated_by_uuid", "created_by", "created_at", "updated_at", "archived_at"),
        ("system_setting_uuid", "setting_key", "setting_value", "created_at", "updated_at", "archived_at"),
        ("setting_key", "setting_value", "updated_at", "archived_at"), {}, "admin", "admin",
        ("system_setting_uuid", "setting_key", "setting_value"), {"created_by": "actor", "updated_by_uuid": "actor"}, {"updated_by_uuid": "actor"}),
}

ROLE_ADMIN = {"administrator", "system_administrator"}
ROLE_MODERATOR = {"moderator", *ROLE_ADMIN}
ROLE_SYSTEM_ADMIN = {"system_administrator"}


# Dedicated workflow endpoints add narrowly scoped writes beyond generic sync.
# The same registry documents these route-only column grants.
from dataclasses import replace
TABLES["user_roles"] = replace(TABLES["user_roles"],
    feature_insert_columns=("user_role_uuid", "user_uuid", "role", "created_at", "updated_at", "archived_at"),
    feature_update_columns=("archived_at", "updated_at"), feature_write_policy="system_admin")
TABLES["listings"] = replace(TABLES["listings"],
    feature_update_columns=("status", "updated_at"), feature_write_policy="moderator")
TABLES["listing_reports"] = replace(TABLES["listing_reports"],
    feature_update_columns=("status", "resolution_note", "updated_at", "archived_at"), feature_write_policy="moderator")
TABLES["moderation_actions"] = replace(TABLES["moderation_actions"],
    feature_insert_columns=("moderation_action_uuid", "listing_uuid", "listing_report_uuid", "action", "note", "created_at", "updated_at"),
    feature_write_policy="moderator", server_insert={"moderator_uuid": "actor", "created_by": "actor"})
