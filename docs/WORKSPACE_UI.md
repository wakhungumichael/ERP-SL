# SL-ERP workspace UI

Home is the pinned default workspace. It shows notifications, pending workflow activities, and assigned tasks using the current organization, branch, and role. The performance Dashboard remains a separate page.

## Organization Settings

Open **Organization Settings** from the system menu. Its overview uses collapsible groups and links to individual screens, each with a return link to the overview.

- **Organization → Workspace → Show Dashboard** controls whether the performance Dashboard is shown for the organization. Save Workspace Settings to apply it. Home stays available; existing Dashboard tabs show a return-to-Home message while it is hidden. This preference does not change data permissions.
- **Access and communication → User management** opens Users or Roles and permissions. Both screens use the selected organization. Users and Roles have no separate sidebar entries.
- Users and Roles share compact section tabs inside User management. Workflow Center, Audit Logs, Backups and System updates inherit the Organization Settings section navigation. The return-arrow icon opens the overview; each tool retains its existing forms, actions and permissions. Audit record types use readable module names while exports and stored identifiers retain their original values.
- **Governance and maintenance** contains Workflow Center, Audit Logs, Backups and System updates. Their former direct URLs still work, with the same administrator permissions. Their separate sidebar entries are removed.
- **Standalone products** show their provisioned organization only. Public Site, subscription marketing, organization creation and the organization switcher are hidden. The API also rejects organization creation, even for a superadmin. Initial organization provisioning remains an operator setup task.
- Standalone sign-in uses one form for installation superadmins and organization users. It validates credentials before selecting an allowed membership; it does not search unrelated organizations to grant access. SaaS keeps its organization sign-in and onboarding workflows.

## Tabs and pages

- Open modules from the left menu. Each module opens or focuses a workspace tab.
- Drag tabs to reorder them, or use the tab menu to move them left or right.
- The tab menu can close the current tab, other tabs, all tabs, or tabs to the right. Home stays open.
- Record forms and detail drawers open as pages inside the current tab. Previous returns to the underlying list. Route history also supports Previous and Next.
- Switching workspace tabs preserves mounted forms and list state. Closing a tab or leaving a record page warns about unsaved input. Cancel explicitly discards that form.
- Tab routes and order are stored in session storage, scoped to the user, membership, organization, branch, and role. Form values are never persisted by the workspace. Refreshing a page does not restore a draft.
- Confirmation dialogs, command palettes, and shell utility panels retain their existing presentation.

## Compact EDMS workspace

Documents, Digital Registry, My Workspace, Workflow Requests, Disposition & Holds, Configurations and Organization Settings share the compact heading, section tabs and icon toolbar. The title is 18px, the section labels are 13px and the combined row is 36px high. Sections that cannot fit move into **More sections**; keyboard users can use the arrow, Home and End keys on visible tabs.

Document capture, scan and bulk upload sit in the repository toolbar with the file plan toggle, search, filters, saved views, save search and permitted table tools. Hover or focus an icon for its description. Search stays approximately 250px wide on desktop. Existing permission checks and export scopes are retained.

Use **Display density** to select Compact, Standard or Comfortable. Compact is the initial desktop setting. The choice is saved in this browser for the current user and organization and applies across workspace tables and the virtualized file plan. It does not change document content or the page size.

At the browser's default text setting, the shared base size is 14px, workspace text is 13px and Compact grid cells are 12px. Standard and Comfortable use 13px and 14px grid text respectively. Browser zoom and text preferences remain available. Desktop login cards are at most 360px wide with 36px fields; mobile fields remain 44px high with 16px text. The installation prompt follows the sign-in card in normal page flow. Registry assignments keep both the officer and department on one line, with the full value available on hover.

The workspace uses 8px outer padding. Documents and Digital Registry scroll their records inside the grid, with sticky headers and pagination outside the scrolling records. The file plan scrolls separately. Drag its divider, or focus the divider and use Left/Right, Home or End to resize it. Collapse/restore it from the toolbar. The main sidebar collapses independently. **Full workspace** temporarily hides the sidebar and top application bar; press Escape or use **Exit full workspace** to restore them. A dialog that handles Escape keeps its normal close behavior first.

Standalone application names use the configured organization name when a legacy supplier name is encountered. Organization Settings uses neutral system labels and update details use readable product/module names; stored identifiers, permissions and copyright notices in source remain intact.

Organization Settings keeps its collapsible overview groups and the existing standalone restrictions. Its compact section navigation does not add organization creation or public-site controls to a standalone installation.

### Local visual review

Use the running local workspace on port 5173:

```powershell
$env:UI_TEST_URL='https://localhost:5173'
$env:UI_TEST_SCOPE='typography'
node scripts/test-compact-workspace.mjs
```

On Windows the suite uses installed Microsoft Edge; `UI_TEST_BROWSER` can select another installed Playwright browser channel. API responses are intercepted sample data. No production data, scanner or Office server is used. The suite checks all seven screens at 100% browser zoom and 1366x768, 1440x900 and 1920x1080, plus a 390px mobile overflow case. It also checks icon accessibility, density persistence, independent scrolling, sticky headers, visible pagination, file plan resize/collapse, capture forms, column visibility and read-only permissions.

Review `output/compact-workspace/index.html` for the before/after comparison and `output/compact-workspace/after/results.json` for the layout metrics and passed checks. Before images must be captured from the baseline with `UI_CAPTURE_PHASE=before` before applying a new visual change; do not overwrite them with the refined UI. For the six nested administration tools, run `$env:UI_TEST_SCOPE='settings-tools'; node scripts/test-compact-workspace.mjs` in PowerShell. Screenshots and results are written to `output/organization-settings-tools/` without replacing the repository baseline images. The output directory is ignored by Git. This refinement is local pending review; screenshots and mocked tests do not constitute a deployed-server acceptance test.

The latest typography comparison is `output/typography-review/index.html`; its 35 acceptance groups include all three requested desktop sizes, a 1280x550 CSS viewport at device scale 1.5, mobile login, density persistence, and the file plan expanded beside assigned registry records. The original redesign baseline is retained separately.

## Table controls

Shared tables use a neutral compact toolbar, with the organization's primary color retained for selected navigation and accents. Search, filters, available module actions, refresh, permitted exports/printing, column visibility, and selected-record actions are grouped together. The combined page heading and section tabs sit directly above the toolbar.

On mobile, search and Filters stay visible. The tools menu contains secondary actions. Wide tables scroll within their own frame. Page controls and row counts stay below the records.

Existing server search, pagination, permissions, and action handlers are retained. Generic table search/filters and Export displayed rows operate on the currently loaded rows. Existing module-specific exports retain their original scope. Tables with existing pagination do not receive a second client paginator. Other tables paginate loaded rows locally.

## Validation

A completed weighbridge ticket with an outstanding payment can still receive payment, including older completed tickets without a separate approval flag. Collection does not reopen or approve the ticket. Paid tickets reject duplicate collection; rejected tickets and operations with payments disabled remain ineligible. Payment validation errors are displayed as readable messages.

For weighbridge first weights that require payment, record the non-Debt payment with **Receive Payment** before approving the ticket. The transaction screen explains the pending payment and disables approval; the API and Workflow Center enforce the same rule. Recording payment keeps the ticket awaiting approval. Debt and operation types with payment disabled are exempt. A paid draft is locked against edits that could replace its recorded payment.

Authorized officers can edit a vehicle from **Weighbridge → Vehicles → Edit**, including its plate, customer, type and active status. The action requires vehicle-change permission and keeps organization scoping.

From the repository root, use Linux/WSL with Node and pnpm:

```bash
pnpm run typecheck
pnpm --filter @workspace/erp-ui run build
```

The interaction suite uses mocked API data and never modifies live ERP records. Install the Playwright Chromium test browser and its Linux dependencies if needed, then run a separate frontend server:

```bash
pnpm exec playwright install --with-deps chromium
pnpm --filter @workspace/erp-ui exec vite --host 127.0.0.1 --port 5193
```

In another terminal:

```bash
pnpm run test:workspace-ui
pnpm run test:product-workspace
```

Set `UI_TEST_URL` to use another local test port. To test the already-running Windows HTTPS workspace without starting another frontend, use:

```powershell
$env:UI_TEST_URL='https://localhost:5173'
$env:UI_TEST_BROWSER='msedge'
node scripts/test-workspace-ui.mjs
node scripts/test-product-workspace.mjs
```

These browser suites accept the local development certificate only in their isolated localhost test contexts. They refuse remote targets and intercept API calls with sample data. Application HTTPS certificate verification remains enabled. Screenshots and temporary test output are written under `tmp/workspace-ui/`.

The suite covers Home, workspace history and corrupt stored-state recovery, row selection/actions, server search, column filtering, pagination and row size, record pages, save handlers, unsaved-change protection, tab reorder/close/restore, displayed-row CSV/printing, mobile layouts, module smoke rendering, and route permission/module guards.

## Local release readiness

The compact workspace changes are maintained in the SL ERP branch, with a tested compatibility backport on `metrix-deployment`. Committing or pushing this source does not publish a signed product release or install the UI on a client. The screenshots in `output/organization-settings-tools/` and `output/compact-workspace/` describe local mocked checks, not the current appearance of a deployed server.

EDRMS exports must include shared stylesheet dependencies as well as React imports. The exporter follows local CSS imports and asset URLs, and its contract test checks that `compact-workspace.css` is present. A source ZIP is only a local review artifact until it is built from a reviewed committed revision, verified and published through the central release authority. KSB administrators then use Organization Settings to approve the matching signed update.

The Metrix compatibility backport uses the main codebase's shared workspace components, browser-style tabs, table controls, density settings, page forms, compact typography and Organization Settings navigation. Compatibility adapters retain the older branch's API calls and vehicle, payment, hardware and workflow handlers. Users, Roles, Workflow Center, Audit Logs and Backups open inside Organization Settings; its overview groups collapse independently. Its typecheck/build, 24 visual cases at the three desktop sizes and the full 15-module workspace regression passed. Source checks preserve API calls in 92 adapted page files. See `output/metrix-workspace-review/index.html` for before/after screenshots, staged source and hashes. The UI candidate is not installed on Metrix. The separately deployed `metrix-completed-payment-20261203` payment-only fix retains the old production UI; see the central release control log for verification and rollback details.

Metrix licensing/update-agent onboarding remains separate work: it needs dependency and migration reconciliation, a compatible signed release and a deployment rehearsal. The local UI preview does not enable central updates. An EDRMS package cannot be used for that upgrade. Keep shared UI changes in the main source, regenerate product exports from it, and apply only reviewed compatibility changes to the Metrix branch until it can use the same release pipeline.

The instructional paragraph beginning "Your Home tab stays open" has been removed from the shared Home page. Local file inspection is now operational with the private ClamAV daemon and automatically launched records worker. All 36 local KSB file versions returned Clean; eight PDFs are unsigned, two legacy PDF files fail strict PDF parsing, and the other 26 files have signature verification marked Not Applicable. These are local results, not a KSB server deployment. Configure approved signature trust roots before claiming verification of signed PDFs. Setup, backfill and standalone overlay instructions are in `docs/EDRMS_IMPLEMENTATION.md`.
