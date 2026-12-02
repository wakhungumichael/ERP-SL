"""Starter EDRMS responsibilities using existing selected-role permissions.

Permissions are a role baseline, not a bypass of document access, lifecycle,
workflow assignment or distinct-officer requirements.
"""
BASE = {"SL_Records.view_document"}
FORWARD = {"Platform_Core.forward_workflow", "Platform_Core.view_workflowinboxitem"}
ROLE_SPECS = {
    "reader": ("EDRMS Reader", BASE),
    "author": ("EDRMS Author", BASE | FORWARD | {"SL_Records.add_document", "SL_Records.change_document"}),
    "registry": ("EDRMS Registry Officer", BASE | FORWARD | {
        "SL_Records.add_document", "SL_Records.change_document", "SL_Records.register_document"}),
    "approver": ("EDRMS Approver", BASE | {
        "Platform_Core.view_workflowinboxitem", "Platform_Core.approve_workflow"}),
    "records": ("EDRMS Records Officer", BASE | {
        "SL_Records.change_document", "SL_Records.register_document", "SL_Records.declare_document",
        "SL_Records.manage_document_access", "SL_Records.dispose_document"}),
    "disposition": ("EDRMS Disposition Approver", BASE | {"SL_Records.dispose_document"}),
    "legal": ("EDRMS Legal Hold Officer", BASE | {"SL_Records.manage_legal_hold"}),
    "config": ("EDRMS Configuration Manager", BASE | {"SL_Records.manage_record_configuration"}),
    "auditor": ("EDRMS Auditor", BASE | {
        "Platform_Core.view_tenant_audit_logs", "Platform_Core.view_tenant_access_logs", "Platform_Core.export_audit_logs"}),
}
