# ERP System Uniformity Review

Date: 1 December 2026

System: SL ERP

Purpose: Establish how consistently the ERP presents information, handles actions, enforces access, and shares business data, then define the changes needed for one coherent system.

## Overall assessment

**The ERP has a usable shared foundation, but module behavior and presentation are not yet uniform.** The main work is to bring existing modules into conformance with the shared components and contracts. A fresh redesign of every screen would discard working navigation, permissions, and workflow behavior without addressing the most serious gaps.

Uniformity must cover behavior as well as appearance. The review reproduced an authorization gap, misleading success feedback, inaccessible list records, inconsistent authentication, and failed inventory requests appearing as valid zero counts. These take precedence over colors and spacing.

The recommended sequence is:

1. Correct authorization, request handling, pagination, and unavailable-data behavior.
2. Establish one common standard for each page class and move visual differences into shared tokens.
3. Migrate modules in controlled batches, preserving their business rules and specialized workspaces.
4. Make the standard part of release checks, with both permitted and denied user scenarios.

The findings below concern the current working tree, which includes ongoing, uncommitted implementation. They are a review of this source snapshot and targeted local behavior, rather than certification of a deployed release.

## Coverage and evidence

| Area | Coverage |
| --- | --- |
| Web source inventory | All 125 TSX files under `artifacts/erp-ui/src/pages`, including route screens, supporting components, and compatibility wrappers |
| Routing | 137 `Route` declarations with a path in `App.tsx`: 136 literal declarations representing 135 distinct literal patterns, plus the dynamic HR route template; aliases and parameterized paths are included |
| Backend API inventory | 124 Python files under `backend/Platform_API/modules`, including 56 test files, across 13 domain directories and shared helpers |
| Detailed source review | Shared shell, workspace state, task-page presentation, tables, toolbars, pagination, form errors, permissions, API helpers, and representative business flows in every web module family |
| Business data | Customer, CRM company, supplier, product, requisition, purchase order, inventory, billing, workflow, and record relationships |
| Supporting surfaces | Native mobile layouts, authentication, CRM and shared API/theme code; auxiliary Express routes; OpenAPI and generated transport |
| Browser regression | Existing shared workspace suite, including 15 module routes and desktop/phone interactions, with mocked APIs |
| Focused browser probes | Supplier pagination and rejected saves at 1440px and 390px; inventory HTTP 503 behavior at 1440px |
| Backend probes | Supplier authorization and Token/Bearer behavior in an isolated SQLite test database |

The [page inventory](../output/erp-uniformity-review/page-inventory.csv) lists every inventoried web file. The [source inventory](../output/erp-uniformity-review/source-inventory.json) contains component markers, imports, and route declarations. The [backend inventory](../output/erp-uniformity-review/backend-source-inventory.json) records source files and API classes. These are inventories, not compliance scores: a component may receive its heading or errors through another component.

Browser probes intercept every API request and use synthetic records. Backend probes create and destroy their own test database. No business records were created in the running ERP. Native mobile execution, real scanner/scale operation, payment-provider settlement, and Microsoft/OnlyOffice editing round trips are outside the runtime evidence here.

## What should be retained

| Existing foundation | Why it matters | Evidence |
| --- | --- | --- |
| Shared authenticated shell and workspace tabs | Modules already share navigation, tab state, and a common working area | [App](../artifacts/erp-ui/src/App.tsx), [workspace outlet](../artifacts/erp-ui/src/components/erp/workspace/workspace-outlet.tsx) |
| Forms and detail surfaces inside the workspace | Shared Dialog and Sheet presentation already turns ordinary record actions into task pages, with focus and dirty-state handling | [Dialog presentation](../artifacts/erp-ui/src/components/ui/dialog.tsx#L27), [page flow](../artifacts/erp-ui/src/components/erp/workspace/page-flow.tsx) |
| Common listing controls | Search, filtering, column visibility, displayed-row export, printing, and pagination already have reusable foundations | [table](../artifacts/erp-ui/src/components/ui/table.tsx), [listing scope](../artifacts/erp-ui/src/components/erp/listing/listing-scope.tsx), [toolbar](../artifacts/erp-ui/src/components/erp/listing/table-toolbar.tsx) |
| Shared heading and detail-header components | Common title hierarchy and contextual Back navigation do not need to be rebuilt | [workspace page](../artifacts/erp-ui/src/components/erp/workspace/workspace-page.tsx), [record header](../artifacts/erp-ui/src/components/erp/record-workspace-header.tsx) |
| Active organization and role helpers | There is an established basis for server-enforced permissions and client action visibility | [backend scope and permissions](../backend/Platform_API/modules/mixins.py#L24), [workspace access](../artifacts/erp-ui/src/lib/workspace-access.ts) |
| Connected business flows | Sales and receipts already connect to inventory; supplier bills reference the CRM supplier; CRM opportunity conversion resolves a customer | [inventory services](../backend/SL_Inventory/services.py), [procurement models](../backend/SL_Procurement/models.py#L403), [CRM customer resolution](../backend/Platform_API/modules/crm/views.py#L421) |
| EDRMS controls | Record lifecycle, version approval, private files, legal holds, and retention need to remain domain-specific | [records access](../backend/SL_Records/access.py), [records detail](../artifacts/erp-ui/src/pages/records/detail.tsx) |

The August architecture reviews are useful historical context, but several gaps described there have since changed. Inventory now has warehouse, balance, movement, and reservation models; SalesCustomer is a permission proxy over the shared customer; requisition lines have a product relationship. Those capabilities should not be described as absent in a new implementation plan. See [inventory models](../backend/SL_Inventory/models.py), [SalesCustomer](../backend/SL_Sales/models.py#L15), and [requisition lines](../backend/SL_Procurement/models.py#L94).

## Priority findings

Priority meanings: **P0** requires immediate authorization correction; **P1** affects the correctness or trustworthiness of routine work; **P2** is a material consistency, usability, or maintainability gap; **P3** is follow-up consolidation. Priorities reflect this review, not an agreed delivery schedule.

| ID | Priority | Finding | Evidence level | Main consequence |
| --- | --- | --- | --- | --- |
| U01 | P0 | Supplier creation does not enforce the selected role's add permission | Reproduced in isolated database | An authenticated tenant member without add permission can create a supplier |
| U02 | P1 | Supplier form reports success after an HTTP 400 | Reproduced on desktop and phone | User believes a rejected record was saved |
| U03 | P1 | Supplier list ignores server pagination metadata | Reproduced on desktop and phone | The unfiltered list cannot reach records beyond the first API page |
| U04 | P1 | Vendor page sends Bearer authentication to a Token endpoint | Source confirmed and backend header probe | Token-only users receive access failures |
| U05 | P1 | Inventory replaces HTTP failures with empty collections and zero summaries | Reproduced with nine HTTP 503 responses | Unavailable data appears to be valid zero inventory |
| U06 | P2 | List contracts and pagination strategies vary by module | Source confirmed | Each screen needs its own data-handling rules |
| U07 | P2 | Form validation and error presentation have multiple implementations | Source confirmed | Users encounter different correction and recovery behavior |
| U08 | P2 | EDRMS and ordinary ERP screens use different visual token systems | Source confirmed | Brand, typography, and toolbar treatment vary within the same shell |
| U09 | P2 | Status styling and lifecycle values are defined independently | Source confirmed | Similar states have inconsistent labels and visual meaning |
| U10 | P2 | Currency and dates are formatted locally, sometimes with hardcoded defaults | Source confirmed | Organization settings do not consistently determine presentation |
| U11 | P2 | Query scope and refresh behavior are inconsistent | Source confirmed | Correctness depends on broad cache clearing and refresh heuristics |
| U12 | P2 | Mobile tables and form labels need a shared accessibility standard | Visual and source evidence | A screen can fit the viewport while remaining difficult to use |
| U13 | P2 | Shared master ownership is only partially consolidated | Source confirmed | Procurement and CRM can describe one party through different identities |
| U14 | P2 | OpenAPI covers only a subset of the ERP domains | Source inventory | Generated contracts cannot provide system-wide consistency |
| U15 | P2 | Manufacturing and Retail overview routes present implementation/design guidance as product content | Source confirmed | Users may interpret planned capability as available operational functionality |
| U16 | P2 | Native mobile uses its own theme and a smaller access/navigation model | Source confirmed | Web uniformity does not automatically extend to the native app |
| U17 | P3 | Large page files and legacy route aliases increase the cost of standardization | Source inventory | Repeated changes are harder to make and verify consistently |

### U01 Supplier action authorization

`SupplierViewSet` declares `IsAuthenticated`, scopes the queryset to the tenant, and assigns the tenant during creation. It does not require the active role's supplier create permission. These controls answer different questions: tenant scoping restricts which organization's data is used; it does not decide which actions the member may perform.

The isolated probe created a non-admin member in a role with no supplier permissions, confirmed the user lacked `SL_CRM.add_supplier`, then posted to `/api/crm/suppliers/`. The response was **201**, where the intended permission contract would require **403**. This demonstrates an action-authorization gap within a tenant; it does not establish cross-tenant data exposure.

Evidence: [view](../backend/Platform_API/modules/crm/views.py#L577), [probe results](../output/erp-uniformity-review/backend-probes.json), [probe code](../output/erp-uniformity-review/backend-probes.py).

Required change: enforce view/add/change/delete permissions on the server, using the active organization and selected role. Reflect the same permissions in action visibility. Review the other CRM viewsets and comparable older endpoints using the same pattern, with explicit denial tests before claiming equivalent findings there.

### U02 Rejected supplier saves appear successful

The supplier mutation calls `response.json()` without checking `response.ok`. Parsing a JSON error does not reject the promise, so the success callback displays “Supplier added,” closes the form, and resets its input.

The browser probe returned HTTP 400 with an email validation error. Both desktop and phone showed the success toast and closed the form.

Evidence: [mutation](../artifacts/erp-ui/src/pages/crm/suppliers.tsx#L106), [observations](../output/erp-uniformity-review/ui-probes.json), [phone capture](../output/erp-uniformity-review/suppliers-error-success-390.png).

Required change: reject non-success responses through the shared error parser, keep the form and entered values open, attach the email message to its field, and show success only after a successful response. Apply the same transport rule to queries so an HTTP error cannot become an empty success result.

### U03 Supplier records disappear beyond the first server page

The supplier request sends search but no page controls. The page reads `results` and ignores `count`, `next`, and `previous`. The shared table then paginates only the loaded records.

With a synthetic API response containing 75 total suppliers and 50 first-page results, the UI showed **“1-25 of 50”** with two local pages. No request was made for the next API page. Searching can retrieve matching records, but it does not repair the incomplete unfiltered register.

Evidence: [query and result extraction](../artifacts/erp-ui/src/pages/crm/suppliers.tsx#L30), [probe observations](../output/erp-uniformity-review/ui-probes.json).

Required change: use one server-driven paginator, carry total count through to the footer, and pass page/page size/search/order to an endpoint that supports them. Do not solve this by fetching an arbitrarily large first page.

### U04 Vendor authentication differs from the server contract

The vendor page sends `Authorization: Bearer ...`. Configured Django application-token authentication uses `Token ...`. In the isolated probe, the same credential produced **200** with Token and **403** with Bearer against `/api/purchases/vendors/`.

Evidence: [vendor request](../artifacts/erp-ui/src/pages/purchases/vendors.tsx#L35), [authentication configuration](../backend/SL_ERP/settings.py#L185), [results](../output/erp-uniformity-review/backend-probes.json).

Required change: use the shared Django request transport for this page. The generated web transport already sends `Token`; its comments still describe Bearer and should be corrected to prevent reintroducing the mismatch. External OAuth/JWT integrations retain their own documented authentication schemes.

### U05 Inventory failures appear as valid empty data

`useInventoryWorkspaceData` requests nine resources and substitutes empty arrays or zero summaries for non-success responses. The stock screen consequently renders normal zero cards and “No items match the current filters.” It also fetches unrelated resources together, so each page inherits a wider dependency set than its visible purpose suggests.

The probe returned HTTP 503 for all nine resources. The screen showed zero catalog items, zero stock candidates, and zero ready items, with no service-unavailable message.

Evidence: [shared query](../artifacts/erp-ui/src/pages/inventory/shared.ts#L194), [response fallbacks](../artifacts/erp-ui/src/pages/inventory/shared.ts#L235), [screen capture](../output/erp-uniformity-review/inventory-unavailable.png).

Required change: distinguish empty data, unavailable data, and partially available data. Mark affected metrics unavailable, offer Retry, and retain previously loaded data only with a clear stale-data indication. Split resource queries by screen need or use a server summary contract with explicit partial-failure semantics.

### U06 API and list contracts vary

The API includes shared success envelopes, raw arrays, named collections such as `{customers: [...]}`, and paginated `{count, next, previous, results}` responses. Sales customers use a named collection; inventory list views return arrays; CRM generic viewsets use DRF pagination; HR and Records use explicit paginators.

Evidence: [shared envelopes](../backend/Platform_API/modules/api.py#L9), [sales customer list](../backend/Platform_API/modules/sales/views.py#L1896), [inventory list views](../backend/Platform_API/modules/inventory/views.py#L174), [HR paginator](../backend/Platform_API/modules/hr/workforce.py#L65).

Required change: define a common internal frontend `PageResult<T>` and error model, with adapters for existing endpoints. Migrate public API contracts deliberately and preserve compatibility. High-volume registers should use server-side search, ordering, paging, and counts; explicitly bounded reference lists can remain client-side.

### U07 Form errors differ across modules

The repository already documents shared inline validation. Direct source markers show only `weighment-entry.tsx` using `useFormErrors` and the shared inline-error components. Records has a separate, useful `FieldError` implementation backed by the same error parser; other pages use request-wide toasts or local failure messages. These markers measure adoption, not whether every remaining form lacks validation.

For example, Sales customer saving extracts a first message into a toast, while the new purchase order form reports missing supplier/date fields through a toast. Records fields can receive per-field messages and `aria-invalid` state.

Evidence: [existing standard](ERP_LISTING_FORM_WORKFLOW_STANDARD.md), [Sales customer save](../artifacts/erp-ui/src/pages/sales/customers.tsx#L113), [purchase order form](../artifacts/erp-ui/src/pages/procurement/purchase-orders.tsx#L94), [Records field errors](../artifacts/erp-ui/src/pages/records/shared.tsx#L543).

Required change: standardize the error object and user behavior, then reuse or adapt existing field components. Required markers, field messages, form summaries, focus to the first invalid field, busy states, and preserved input should work consistently. Toasts should remain success/request-wide feedback, with field errors shown in the form.

### U08 Visual foundations differ within one shell

The ordinary shared toolbar uses the tenant primary color. Records explicitly overrides it to a neutral surface, and the repository uses its own palette, Segoe UI font, fixed green action styling, and 44/46px controls. Shared toolbars otherwise use 36px controls. Other page headings independently select `text-2xl` or `text-3xl`, weight, padding, and spacing.

Evidence: [shared toolbar CSS](../artifacts/erp-ui/src/index.css#L175), [Records override](../artifacts/erp-ui/src/index.css#L244), [repository tokens](../artifacts/erp-ui/src/index.css#L324), [shared header](../artifacts/erp-ui/src/components/erp/workspace/workspace-ui.tsx#L13).

Required change: promote the chosen toolbar, heading, control-size, border, and surface rules into shared theme-aware tokens. Retain the EDRMS file explorer, viewer, and registry structures while using the same typography and interaction primitives. Hardcoded white/green surfaces need theme checks; no dark-mode contrast result is claimed here.

### U09 Status meaning and presentation need a shared mapping

CRM, Sales, Finance, Projects, and Records define separate palettes and status labels. Purchase orders use values such as `Draft` and `Approved`; Sales orders use lowercase lifecycle values; weighbridge has its own operational states. Records appropriately separates record status from approval/workflow status.

Evidence: [purchase order states](../backend/SL_Procurement/models.py#L214), [Sales order states](../backend/SL_Sales/models.py#L211), [project status tones](../artifacts/erp-ui/src/pages/projects/workspace.tsx#L92), [CRM stage styles](../artifacts/erp-ui/src/pages/crm/companies.tsx#L61).

Required change: introduce a shared semantic status component with domain mappings for label, tone, icon, and explanation. Preserve domain-specific lifecycles. A posted journal, paid invoice, approved requisition, completed task, and declared record are different business facts even if they share a positive tone.

### U10 Currency and dates are inconsistent

Organization settings expose default currency and timezone, while several Finance/Sales pages format values with a hardcoded `KES` prefix. CRM and Records use browser-default `toLocaleDateString()`. Inventory has another local formatter with a KES default. The same timestamp or amount can therefore be presented differently across modules or browser environments.

Evidence: [organization settings](../artifacts/erp-ui/src/pages/platform/company-settings.tsx#L1990), [journal formatter](../artifacts/erp-ui/src/pages/accounting/transactions.tsx#L24), [CRM dates](../artifacts/erp-ui/src/pages/crm/companies.tsx#L146), [Records dates](../artifacts/erp-ui/src/pages/records/shared.tsx#L305), [inventory currency](../artifacts/erp-ui/src/pages/inventory/shared.ts#L178).

Required change: centralize display formatting. Use a document's own currency where provided, otherwise the organization default. Distinguish date-only business fields from timestamps; apply the organization timezone to timestamps without shifting a date-only value through UTC. Use shared numeric alignment and precision rules.

### U11 Cache scope and refresh depend on different conventions

Records query keys include token, organization, branch, role, and path. Some older queries include only a feature name and search; inventory keys include token alone. The shell removes or invalidates queries on context switches, which is an existing mitigation. The generic table refresh also matches query keys by words from the route and can fall back to invalidating all active queries.

Evidence: [Records scope](../artifacts/erp-ui/src/pages/records/shared.tsx#L249), [supplier key](../artifacts/erp-ui/src/pages/crm/suppliers.tsx#L32), [inventory key](../artifacts/erp-ui/src/pages/inventory/shared.ts#L198), [switch handling](../artifacts/erp-ui/src/components/shell.tsx#L500), [refresh heuristic](../artifacts/erp-ui/src/components/ui/table.tsx#L199).

Required change: create shared query-key factories scoped to membership/organization/branch/selected role as relevant. Let each register provide its explicit refresh and mutation invalidation targets. Verify that switching context never briefly presents another context's cached results; a cross-tenant cache leak was not demonstrated in this review.

### U12 Mobile and accessibility need behavioral acceptance criteria

At 390px, the supplier table compresses five columns and wraps supplier names/payment terms across several lines. It avoids whole-page overflow but becomes difficult to scan. Supplier form labels are separate siblings without matching `htmlFor`/input IDs. Other areas, such as HR's wrapped labels and shared keyboard-aware table rows, show existing patterns worth reusing.

Evidence: [phone view](../output/erp-uniformity-review/suppliers-pagination-390.png), [supplier fields](../artifacts/erp-ui/src/pages/crm/suppliers.tsx#L124), [keyboard row behavior](../artifacts/erp-ui/src/components/erp/listing/data-table.tsx#L170).

Required change: preserve readable column minimum widths with table-local scrolling, or adopt a documented mobile record-summary layout. All inputs need accessible names independent of placeholders; errors need programmatic associations; icon actions need names; focus and keyboard return must remain intact. Formal accessibility conformance requires a separate measured audit.

### U13 Shared business identity is incomplete

Sales reuses the shared customer master, but CRM companies remain separate records with an optional linked customer. Supplier bills reference `SL_CRM.Supplier`, whereas purchase orders store supplier name/email/phone without a supplier foreign key. `SL_Sales.Product` and the weighbridge commodity `Item` also represent distinct concepts that need an explicit mapping policy where businesses expect one catalog.

Evidence: [CRM company link](../backend/SL_CRM/models.py#L47), [Sales customer proxy](../backend/SL_Sales/models.py#L15), [purchase order supplier fields](../backend/SL_Procurement/models.py#L245), [bill supplier](../backend/SL_Procurement/models.py#L403), [weighbridge Item](../backend/SL_Weighbridge/models.py#L328).

Required change: document the authoritative owner and identifier for each master. Add a supplier relationship to purchase orders while retaining immutable commercial snapshots. Define party deduplication, merge, and synchronization rules. Keep stock products, services, and operational commodities distinct where their meanings differ; use explicit relationships when they refer to the same business item.

### U14 The API specification is not system-wide

The checked-in OpenAPI file contains 35 path entries: one health path, 21 platform paths, seven commercial-weighbridge paths, and six payments paths. It does not describe the current CRM, Sales, Procurement, Inventory, Finance/accounting, HR, Projects, or Records API families.

Evidence: [OpenAPI](../lib/api-spec/openapi.yaml), [current Django API families](../backend/SL_ERP/urls.py#L33).

Required change: choose and maintain the authoritative schema source for all API domains, then generate clients/types and validate response contracts against it. Keep handwritten endpoint adapters during migration. The auxiliary Express service currently mounts only its health router; it should not become a second implementation of Django business APIs.

### U15 Planned capability appears in operational navigation

Manufacturing and Retail overview screens contain design guidance such as what MRP, POS, loyalty, and production costing “should” do. These are useful planning notes, but the routes do not by themselves establish implemented production or retail transaction workflows.

Evidence: [Manufacturing overview](../artifacts/erp-ui/src/pages/industry/manufacturing-overview.tsx), [Retail overview](../artifacts/erp-ui/src/pages/industry/retail-overview.tsx).

Required change: publish a clear capability state and keep architecture guidance in documentation. Operational menus should show implemented tasks; any retained preview should explicitly explain its available actions. Module descriptions, licensing, and user-facing readiness must agree.

### U16 Native mobile is a separate consistency task

The native app has a fixed rust palette, a smaller user/session model, static tab definitions, and separate CRM list/query implementations. Its API helper correctly uses Django Token authentication, but web theme, menu, and context standards are not automatically shared with native code.

Evidence: [mobile colors](../artifacts/mobile/constants/colors.ts), [auth context](../artifacts/mobile/context/auth.tsx), [tabs](../artifacts/mobile/app/(tabs)/_layout.tsx), [CRM queries](../artifacts/mobile/app/crm/index.tsx#L83).

Required change: share semantic token definitions and business vocabulary, and align organization/role/module context with the web contract. Native navigation and touch layout can remain platform-appropriate. Do not claim native feature parity from the responsive web checks.

### U17 Consolidation and maintainability

Twenty inventoried page files exceed 1,000 lines. Organization settings, accounting reports, records detail, workflow configuration, and weighbridge settings combine large amounts of state, transport, form, and presentation logic. Routes also retain Finance/Accounting, Purchases/Procurement, and invoice compatibility aliases; `/procurement/bills` is declared twice.

Evidence: [inventory](../output/erp-uniformity-review/source-inventory.json), [routes](../artifacts/erp-ui/src/App.tsx), [organization settings](../artifacts/erp-ui/src/pages/platform/company-settings.tsx).

Required change: extract shared behavior while migrating affected screens, then split by responsibility. Declare a canonical navigation URL for each workspace and retain old bookmarks through intentional aliases or redirects. File length is a maintenance signal, not proof that a page is defective.

## Module review and implementation order

Counts below refer to source files under `pages`, not distinct menu entries. Several domains also use shared components outside that directory.

| Module family | Reviewed surface | Assessment and next work | Priority |
| --- | --- | --- | --- |
| Shell and Home | Authenticated shell, tabs, Home, dashboards, access rules | Preserve working tabs/context; standardize query scope, vocabulary, and capability-driven actions | P1/P2 |
| Weighbridge | Seven weighbridge files, two transaction files, customer/vehicle registers, live weight | Strong operational workflows and inline-error example; align legacy forms, status/formatting, and action placement | P2 |
| Sales | Seven files for customers, products, estimates, orders, recurring billing, statements, invoice wrapper | Preserve shared masters and conversion flows; standardize validation, currencies, pagination, and detail return context | P2 |
| Finance and Payments | Six accounting files, two invoice files, payment methods, four purchases files | Correct vendor header; align payable/receivable/journal headers and errors; define export and totals scope consistently | P1/P2 |
| CRM | Seven files | Fix supplier authorization, false success, and paging first; then align company/people/opportunity controls and master ownership | P0/P1 |
| Procurement | Six files plus purchases/bills/payment queue | Requisitions already use a common workspace and access flags; bring PO/receipt forms and supplier identity to the same standard | P2 |
| Budgeting and plans | Two budgeting files and shared procurement-plan mode | Retain explicit scope and load-error handling; normalize form validation, statuses, linked records, and summary semantics | P2 |
| Inventory | Four screen files and shared data hook | Correct unavailable-data behavior; separate query dependencies; standardize server counts and warehouse/branch scope | P1 |
| HR | Three files with multiple workforce modes | Preserve employee/leave/service permissions; use shared field errors, date handling, and consistent list/detail behavior | P2 |
| Projects and Tasks | Eight files | Existing common workspace and configuration are useful; standardize status tones, form recovery, query factories, and related registers | P2 |
| Ticketing | Five files | Queue already exposes creation capabilities and linked task flows; align errors, list/detail controls, and configuration presentation | P2 |
| Records and EDRMS | 24 files including supporting capture/viewer components | Preserve explorer/viewer/registry and lifecycle distinctions; align visual tokens, shared fields, export-scope wording, and configuration layout | P2 |
| Reporting | One general reports file plus Finance/Projects/CRM reports | General dashboard primarily concerns weighbridge operations/collections; make report ownership, filters, currency, totals, and export scope explicit across domains | P2 |
| Platform administration | 17 files including wrappers/settings subpages | Consolidate large settings/forms, validation, action naming, dangerous-action confirmation, and module/readiness vocabulary | P2/P3 |
| Manufacturing and Retail | Industry overview files | Separate planning content from available operational capability; avoid presenting these overviews as functional transaction modules | P2 |
| Native mobile | Eleven route/layout TSX files plus shared context/API/theme | Align tokens, access context, paging, error feedback, and terminology; verify separately on native devices | P2 |
| Public and authentication | Login, landing/marketing/privacy, shared-document routes | Retain distinct public layouts; reuse organization branding, accessible fields, and error vocabulary without adding authenticated workspace controls | P2 |

## Proposed uniformity standard

### Page classes

Uniformity should be consistent within a page class. A register, dashboard, configuration page, file viewer, and live weighing station have different jobs.

| Page class | Required common structure | Allowed specialization |
| --- | --- | --- |
| Dashboard | Organization/context, heading, consistent metrics, date/scope indicator, loading/unavailable states, links to registers | Charts and metrics appropriate to the domain |
| Operational register | Heading, permitted primary action, view/status tabs if useful, one toolbar, records, one paginator | Domain filters, bulk actions, saved views, file-plan explorer |
| Master-data register | Search, relevant filters, correct count, create/edit/view permissions, clear identity and usage | Small bounded catalogs can use explicit client pagination |
| Record detail | Contextual Back, identifier/title, separately labelled statuses, permitted next action, details, related records, audit/history | Viewer, lines, payments, workflow decisions, legal holds |
| Create or edit task | Shared page presentation, grouped fields, required markers, inline errors, summary, primary Save/Submit, Cancel/Back, busy/dirty handling | Dynamic metadata and domain line-item editors |
| Configuration | Same page header and section navigation, permission-aware settings, unsaved-change behavior, clear Save feedback | Connections and readiness checks with truthful capability states |
| Report | Report title, parameter scope, effective date/currency, filtered totals, explicit export scope | Tables/charts and domain-specific measures |
| Live operational tool | Common branding, context and access feedback, named controls, unavailable-device states | Large scale readings, camera feeds, scanner controls, native touch interactions |

### Visual and interaction rules

| Element | Proposed common rule |
| --- | --- |
| Branding | Tenant primary color for primary actions and active navigation; shared semantic colors for status; no module-specific replacement brand palette |
| Toolbar | Adopt one shared theme-aware surface variant. Recommended default: neutral card surface, with tenant color reserved for primary actions and active states |
| Typography | One body font and a shared heading scale; standard workspace title around 24px; display-size headings confined to dashboard/marketing classes |
| Spacing | Shared page gutters, section gaps, panel padding, and table cell density; no per-screen structural overrides to recreate the same layout |
| Controls | Shared compact desktop density and touch-safe narrow-screen variant, selected centrally |
| Primary action | `Add <record>` on registers, `Save changes` for edits, and a precise business verb for transitions such as Submit, Post, Receive, or Declare |
| Secondary actions | Refresh, export, print, and columns in the same relative location; bulk actions show selection scope |
| Return navigation | One contextual Back control that restores list search, filters, page, scroll, and focus |
| Task presentation | Continue using workspace task pages for normal create/edit/view work; reserve modal confirmation for short decisions and destructive actions |
| Status | Shared semantic component with domain-specific labels and distinct lifecycle/approval/payment states |
| Numbers | Right-aligned numeric columns; consistent precision; document currency takes precedence over organization default |
| Dates | Explicit date-only versus timestamp formatting; organization timezone for timestamps; one visible display convention |
| Loading and failures | Distinct initial loading, refreshing, empty, filtered-empty, access-denied, unavailable, conflict, and partial-data states |
| Export | Clearly distinguish `Export this page`, `Export selected records`, and `Export all matching records`; server authorization and filters remain authoritative |
| Accessibility | Programmatic field labels, associated errors, visible focus, keyboard actions, meaningful icon names, and readable mobile columns |

The proposed toolbar treatment is a recommendation for a common shared component. It should be applied once to the design system and checked against existing EDRMS reference requirements, rather than restyled independently in each module.

### Shared data and access contracts

- Use a common Django transport that applies Token authentication, checks HTTP status, preserves field errors, handles empty-body responses, and supports cancellation/uploads through explicit adapters.
- Use a common list result with rows, total count, page, page size, ordering, filters, and well-defined summary scope. Retain endpoint adapters during migration.
- Return action capabilities where they depend on workflow/state/context, and enforce the same decisions again on the server.
- Define which master owns each customer, supplier, product, branch, department, cost center, and account identifier. Preserve document snapshots where commercial/audit history requires them.
- Use scoped query-key factories and explicit invalidation targets for related documents and downstream balances.
- Preserve separate authentication schemes for external integration protocols; common behavior does not require changing third-party contracts.

## Implementation backlog

| Work package | Scope and owner role | Completion criteria |
| --- | --- | --- |
| A1 Authorization correction | Backend lead; U01 | No-permission supplier POST/PATCH/DELETE return 403; legitimate role succeeds; tenant boundary tests remain green; adjacent CRM actions reviewed |
| A2 Request transport corrections | Frontend lead; U02/U04 | Supplier 400 retains input and shows email error; vendor page works with token-only login; no false success on 400/403/409/500 |
| A3 Correct list and data states | Frontend/backend leads; U03/U05 | All 75 supplier fixtures reachable at page size 25; total is 75; failed inventory resources show unavailable/partial state and Retry rather than zero |
| B1 Shared design rules | Product/UI lead; U08/U09/U12 | Approved register, detail, form, configuration, and report examples; shared tokens and status component; desktop/phone/keyboard checks |
| B2 Form contract | Frontend lead; U07 | Common field errors and summaries; labels and focus associations; busy/dirty handling; record data survives a failed save |
| B3 Formatting and query scope | Frontend lead; U10/U11 | Shared currency/date utilities and scoped query-key factories; context-switch checks; explicit refresh callbacks |
| C1 Domain migration | Module owners; module matrix above | Each migrated family meets its page-class checklist without changing its lifecycle/authorization semantics |
| C2 Master-data alignment | Data/backend leads; U13 | Supplier FK/snapshot policy agreed; migration and backfill reviewed; identity ownership and deduplication rules documented |
| C3 Schema and native alignment | API/mobile leads; U14/U16 | ERP domain schemas covered; generated-client contract checks; mobile context/theme/error/paging scenarios verified |
| C4 Capability and documentation cleanup | Product/module owners; U15/U17 | Available features separated from planned ones; canonical routes documented; outdated architecture claims reconciled |

Start with A1–A3. Use the corrected supplier register and the existing requisition/workspace foundations as migration examples. Then migrate Sales/Finance/Procurement/Inventory together because their documents and masters interact, followed by CRM's remaining screens, HR, Projects/Ticketing, Records visual alignment, and Platform settings. Preserve existing EDRMS behavior while extracting common primitives.

## Acceptance and release checks

Each affected module should demonstrate the following before it is considered uniform:

1. The same page class has the same header, toolbar, action hierarchy, density, and return behavior at 1440, 1366, 768, 390, and 320px.
2. A small fixture and a multi-page fixture produce correct records, totals, filters, sorting, and export scope. One server paginator controls a server register.
3. A denied role cannot invoke an action through either the UI or the API. Organization, branch, selected role, and module activation are covered as applicable.
4. HTTP 400, 403, 409, and 500/503 preserve appropriate input and display an actionable state. No unavailable value becomes a valid zero; no rejected save produces success.
5. Keyboard entry, validation focus, nested Back/Escape, cancellation, dirty-state prompts, and focus/scroll restoration work consistently.
6. A non-KES organization/document and timezone boundary render correctly. Date-only fields retain their intended calendar date.
7. Linked flows retain business behavior: opportunity to quote/order; requisition to PO/receipt/bill/payment; stock receipt/reservation; invoice to journal; record capture to review/retention.
8. Native app checks are recorded separately from responsive browser checks, and real integration acceptance is recorded separately from mocked fixtures.

## Verification results and evidence files

| Check | Result |
| --- | --- |
| UI TypeScript check | Passed: `pnpm --filter @workspace/erp-ui run typecheck` |
| Module access and canonical project navigation | Passed: `node scripts/test-module-access.mjs` |
| Navigation-active checks | Passed: four tests |
| Organization landing checks | Passed: four tests |
| Existing shared workspace browser suite | Passed: workspace state/restore and 15 module routes; desktop/phone form, draft, tab, toolbar, paging, CSV/print, and column interactions |
| Targeted UI probes | Five observations recorded: supplier paging and false success at two widths, plus inventory unavailable-data behavior |
| Targeted backend probes | Two counterexamples reproduced: insufficient supplier action authorization and vendor authentication-header mismatch |
| Selected backend business regressions | Passed: 47 tests across Inventory, CRM, Procurement, Projects permissions, HR, and Finance integration |
| Current OnlyOffice readiness regression slice | Passed: four tests against the updated readiness/callback contract |

The counterexample probes assert the observed faulty behavior to make the findings reproducible; their successful execution is **not** a claim that those features are correct.

The initial combined backend run contained 50 tests and one readiness expectation failure while the OnlyOffice implementation and tests were changing in the working tree. The updated four-test readiness slice passed separately; see [current readiness results](../output/erp-uniformity-review/onlyoffice-current-regression.log). The other 47 business regressions passed in the original run. This is targeted regression evidence, not a complete backend test-suite result.

Evidence is in [output/erp-uniformity-review](../output/erp-uniformity-review/): `source-inventory.json`, `backend-source-inventory.json`, `page-inventory.csv`, `workspace-ui.log`, `ui-probes.json`, `backend-probes.json`, `backend-regression.log`, probe scripts, and screenshots. Probe credentials and supplier data are synthetic.

The [findings CSV](../output/erp-uniformity-review/findings.csv) provides the 17 findings for tracking. The [review manifest](../output/erp-uniformity-review/review-manifest.json) records inventory counts and source hashes so later changes can be distinguished from this review baseline.

The current shared workspace suite covers useful interactions but is not a uniformity gate for every route and every domain. The missing denied-role and API-error cases explain why passing smoke checks can coexist with the defects reproduced here. Expand those cases alongside the fixes, then use the inventory as the migration and acceptance checklist.

### Reproducing the review

From the repository root, use the installed workspace dependencies and Python virtual environment:

```powershell
node output/erp-uniformity-review/source-inventory.mjs
node scripts/test-module-access.mjs
node --test scripts/test-navigation-active.mjs
node scripts/test-organization-landing.mjs
pnpm.cmd --filter @workspace/erp-ui run typecheck
.\.venv\Scripts\python.exe output/erp-uniformity-review/backend-probes.py
node output/erp-uniformity-review/validate-report.mjs
```

For browser checks, start the frontend on `http://127.0.0.1:5193`, set `UI_TEST_BROWSER=chrome` for the shared workspace suite, then run `node scripts/test-workspace-ui.mjs` and `node output/erp-uniformity-review/ui-probes.mjs`. The probes use that port and intercept API requests. Stop the temporary frontend after verification. The targeted backend regression labels and results are retained in the regression log; do not run review probes against a production settings module.
