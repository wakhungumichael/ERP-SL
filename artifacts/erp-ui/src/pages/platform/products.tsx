import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Package, Plus, RefreshCw } from "lucide-react";
import { ERPPageTitle } from "@/components/erp/workspace/page-title";
import { SearchableSelect } from "@/components/erp/searchable-select";
import { useAuth } from "@/context/use-auth";
import { useToast } from "@/hooks/use-toast";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

type Composition = {
  modules: string[];
  profile: string | null;
  ready: boolean;
  reason: string;
};
type Page<T> = {
  results: T[];
  count: number;
  next: string | null;
  previous: string | null;
};
function PageButtons({
  page,
  data,
  pending,
  onPage,
}: {
  page: number;
  data?: { count: number; next: string | null; previous: string | null };
  pending: boolean;
  onPage: (page: number) => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t py-3 text-sm">
      <span>
        {data?.count ?? 0} records · page {page}
      </span>
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={pending || !data?.previous}
          onClick={() => onPage(page - 1)}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={pending || !data?.next}
          onClick={() => onPage(page + 1)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
type Product = {
  id: number;
  code: string;
  name: string;
  modules: string[];
  auto_issue: boolean;
  renewal_mode: "manual" | "automatic";
  validation_mode: "online" | "offline";
  offline_grace_days: number;
  resolved: Composition;
};
type Release = {
  id: number;
  uid: string;
  product_name: string;
  version: string;
  tenant_name: string;
  deployment_id: string;
  status: string;
  failure: string;
  source_revision: string;
  archive_sha256: string;
  licence?: { id: number; status: string; expiry_date: string } | null;
  release_notes?: string;
  published_at?: string | null;
};
type Entitlement = {
  id: number;
  product_name: string;
  tenant_name: string;
  deployment_id: string;
  expiry_date: string;
  license_status: string;
  validation_mode: string;
  renewal_mode: "manual" | "automatic";
  reported_version?: string | null;
  last_update_check_at?: string | null;
};
type Activation = {
  validation_mode: string;
  certificate: string;
  public_key: string;
  license_key: string;
  deployment_id: string;
};
type Catalog = {
  modules: Record<string, { requires: string[] }>;
  builder: {
    enabled: boolean;
    clean: boolean;
    revision: string;
    signing_ready: boolean;
  };
};
const base = "/api/platform";

async function api<T>(
  token: string,
  path: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  const response = await fetch(base + path, {
    method,
    headers: {
      Authorization: `Token ${token}`,
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const text = await response.text();
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    if (response.status >= 500) {
      throw new Error(
        `Product administration is unavailable (HTTP ${response.status}). Ask the operator to check the backend and product database migrations, then select Refresh.`,
      );
    }
    throw new Error(
      `The product API returned an unexpected response (HTTP ${response.status}). Check that the frontend is connected to the updated backend, then select Refresh.`,
    );
  }
  if (!response.ok)
    throw new Error(
      typeof body.detail === "string" ? body.detail : JSON.stringify(body),
    );
  return body;
}
function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const empty = {
  code: "",
  name: "",
  modules: ["records"],
  auto_issue: false,
  renewal_mode: "manual" as const,
  validation_mode: "online" as const,
  offline_grace_days: 3,
};

function ProductEditor({
  product,
  onClose,
}: {
  product: Product | null;
  onClose: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [form, setForm] = useState<Omit<Product, "id" | "resolved">>(
    product ?? empty,
  );
  const catalog = useQuery({
    queryKey: ["product-catalog"],
    queryFn: () => api<Catalog>(token!, "/product-catalog/"),
  });
  const resolved = useQuery({
    queryKey: ["product-composition", form.modules],
    queryFn: () =>
      api<Composition>(token!, "/product-catalog/", "POST", {
        modules: form.modules,
      }),
    enabled: form.modules.length > 0,
  });
  const mutation = useMutation({
    mutationFn: () =>
      api(
        token!,
        product
          ? `/product-definitions/${product.id}/`
          : "/product-definitions/",
        product ? "PATCH" : "POST",
        form,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["product-definitions"] });
      onClose();
    },
    onError: (error: Error) =>
      toast({
        title: "Could not save product",
        description: error.message,
        variant: "destructive",
      }),
  });
  return (
    <Dialog
      open
      presentation="page"
      onOpenChange={(open) => !open && !mutation.isPending && onClose()}
    >
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>
            {product ? "Edit product" : "Create product"}
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-5 py-3">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor="product-name">Product name</Label>
              <Input
                id="product-name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div>
              <Label htmlFor="product-code">Permanent product code</Label>
              <Input
                id="product-code"
                disabled={!!product}
                value={form.code}
                onChange={(e) => setForm({ ...form, code: e.target.value })}
                placeholder="client-edrms"
              />
            </div>
          </div>
          <fieldset className="space-y-3">
            <legend className="mb-2 font-medium">Included modules</legend>
            <p className="text-sm text-muted-foreground">
              Core is always included. Required dependencies are added
              automatically.
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              {Object.entries(catalog.data?.modules ?? {}).map(
                ([slug, item]) => (
                  <label
                    key={slug}
                    className="flex items-start gap-2 rounded border p-3 text-sm"
                  >
                    <Checkbox
                      aria-label={slug}
                      checked={
                        slug === "platform-core" || form.modules.includes(slug)
                      }
                      disabled={slug === "platform-core"}
                      onCheckedChange={(checked) =>
                        setForm({
                          ...form,
                          modules: checked
                            ? [...form.modules, slug]
                            : form.modules.filter((x) => x !== slug),
                        })
                      }
                    />
                    <span>
                      <span className="font-medium">{slug}</span>
                      <span className="block text-xs text-muted-foreground">
                        {item.requires.length
                          ? `Requires: ${item.requires.join(", ")}`
                          : "Shared foundation"}
                      </span>
                    </span>
                  </label>
                ),
              )}
            </div>
            {resolved.data && (
              <div className="rounded border p-3 text-sm">
                <p>Package includes: {resolved.data.modules.join(", ")}</p>
                <p className="mt-2">
                  {resolved.data.ready
                    ? `Ready for verified packaging (${resolved.data.profile}).`
                    : resolved.data.reason}
                </p>
              </div>
            )}
            {resolved.error && <p role="alert">{resolved.error.message}</p>}
          </fieldset>
          <fieldset className="space-y-4 rounded border p-4">
            <legend className="px-1 font-medium">
              Annual licence defaults
            </legend>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox
                checked={form.auto_issue}
                onCheckedChange={(checked) =>
                  setForm({ ...form, auto_issue: checked === true })
                }
              />
              Issue a licence automatically after a successful build
            </label>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="renewal">Renewal</Label>
                <SearchableSelect
                  id="renewal"
                  label="Renewal"
                  value={form.renewal_mode}
                  onChange={(value) =>
                    setForm({
                      ...form,
                      renewal_mode: value as Product["renewal_mode"],
                    })
                  }
                  options={[
                    { value: "manual", label: "Manual approval" },
                    { value: "automatic", label: "Automatic annual extension" },
                  ]}
                />
              </div>
              <div>
                <Label htmlFor="validation">Validation</Label>
                <SearchableSelect
                  id="validation"
                  label="Validation"
                  value={form.validation_mode}
                  onChange={(value) =>
                    setForm({
                      ...form,
                      validation_mode: value as Product["validation_mode"],
                    })
                  }
                  options={[
                    { value: "online", label: "Online authority checks" },
                    { value: "offline", label: "Offline annual certificate" },
                  ]}
                />
              </div>
            </div>
            <p className="text-sm text-muted-foreground">
              Automatic renewal extends access each year without a payment
              check. Existing licences keep their saved policy until you change
              it in the licences list.
            </p>
            {form.validation_mode === "online" ? (
              <div>
                <Label htmlFor="grace">
                  Offline grace days after the daily lease
                </Label>
                <Input
                  id="grace"
                  className="max-w-32"
                  type="number"
                  min={0}
                  max={30}
                  value={form.offline_grace_days}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      offline_grace_days: Number(e.target.value),
                    })
                  }
                />
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">
                Disconnected installations accept the signed certificate until
                annual expiry. Revocation takes effect when they next contact
                the authority or the certificate expires.
              </p>
            )}
          </fieldset>
          {catalog.error && <p role="alert">{catalog.error.message}</p>}
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            disabled={mutation.isPending}
            onClick={onClose}
          >
            Back to products
          </Button>
          <Button
            disabled={
              !form.name ||
              !form.code ||
              !form.modules.length ||
              mutation.isPending ||
              resolved.isFetching ||
              !resolved.data
            }
            onClick={() => mutation.mutate()}
          >
            Save product
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function QueueBuild({
  products,
  initialProduct,
  onClose,
  onQueued,
}: {
  products: Product[];
  initialProduct: Product | null;
  onClose: () => void;
  onQueued: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [form, setForm] = useState({
    product: String(
      initialProduct?.id ?? (products.length === 1 ? products[0].id : ""),
    ),
    version: "",
    tenant: "",
    deployment_id: "",
    release_notes: "",
  });
  const catalog = useQuery({
    queryKey: ["product-catalog"],
    queryFn: () => api<Catalog>(token!, "/product-catalog/"),
    refetchInterval: 15000,
  });
  const selectedProduct = products.find((p) => String(p.id) === form.product);
  const builder = catalog.data?.builder;
  const blockers = [
    ...(!builder
      ? [
          catalog.isPending
            ? "Checking build host requirements..."
            : "Build status is unavailable. Refresh the requirements to try again.",
        ]
      : []),
    ...(builder && !builder.enabled
      ? ["A build runner must be enabled on the private build host."]
      : []),
    ...(builder && (!builder.clean || !builder.revision)
      ? [
          "The release source must be reviewed and committed in a clean checkout.",
        ]
      : []),
    ...(selectedProduct && !selectedProduct.resolved.ready
      ? [
          selectedProduct.resolved.reason ||
            "This module selection requires packaging isolation work.",
        ]
      : []),
    ...(builder && selectedProduct?.auto_issue && !builder.signing_ready
      ? [
          "Configure the licence signing key for this product's automatic licence issuance.",
        ]
      : []),
  ];
  const validVersion = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(form.version);
  const validDeployment =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
      form.deployment_id,
    );
  const tenants = useQuery({
    queryKey: ["product-build-tenants"],
    queryFn: async () => {
      const all: {
        id: number;
        name: string;
        status: string;
        is_active: boolean;
      }[] = [];
      let page = 1;
      while (true) {
        const data = await api<{ results: typeof all; next: string | null }>(
          token!,
          `/tenants/?page_size=100&page=${page}`,
        );
        all.push(...data.results);
        if (!data.next)
          return all.filter((t) => t.is_active && t.status === "active");
        page++;
      }
    },
  });
  const mutation = useMutation({
    mutationFn: () =>
      api(token!, "/product-releases/", "POST", {
        ...form,
        product: Number(form.product),
        tenant: Number(form.tenant),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["product-releases"] });
      toast({
        title: "Build queued",
        description:
          "The private build runner will verify the package before enabling download.",
      });
      onClose();
      onQueued();
    },
    onError: (error: Error) =>
      toast({
        title: "Could not queue build",
        description: error.message,
        variant: "destructive",
      }),
  });
  const queueIssues = [
    ...blockers,
    ...(catalog.isError && builder
      ? ["Build status could not be refreshed. Select Refresh requirements."]
      : []),
    ...(!selectedProduct ? ["Choose a product."] : []),
    ...(tenants.isPending
      ? ["Loading client organizations..."]
      : tenants.isError
        ? [
            "Client organizations could not be loaded. Select Retry organizations.",
          ]
        : !tenants.data?.some((t) => String(t.id) === form.tenant)
          ? ["Select an active client organization from the list."]
          : []),
    ...(!validVersion
      ? [
          form.version
            ? "Use a version containing only letters, numbers, dots, hyphens and underscores, starting with a letter or number."
            : "Enter a new release version, for example 1.0.0.",
        ]
      : []),
    ...(!validDeployment
      ? [
          "Enter the client's deployment UUID, or select New UUID for a new installation.",
        ]
      : []),
  ];
  const canQueue = !queueIssues.length && !mutation.isPending;
  return (
    <Dialog
      open
      presentation="page"
      onOpenChange={(open) => !open && !mutation.isPending && onClose()}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Generate a client package</DialogTitle>
        </DialogHeader>
        <div className="space-y-4 py-3">
          <div>
            <Label htmlFor="build-product">Product</Label>
            <SearchableSelect
              id="build-product"
              label="Product"
              value={form.product}
              placeholder="Select product"
              onChange={(value) => setForm({ ...form, product: value })}
              options={products.map((p) => ({
                value: String(p.id),
                label: p.name,
                keywords: [p.code, ...p.resolved.modules],
                description: p.resolved.ready
                  ? p.resolved.modules.join(", ")
                  : "Packaging isolation required",
              }))}
            />
          </div>
          <section
            aria-label="Package generation requirements"
            className="space-y-3 rounded border p-4 text-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-medium">
                {blockers.length || catalog.isError
                  ? "Build setup required"
                  : "Build requirements met"}
              </p>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={catalog.isFetching}
                onClick={() => catalog.refetch()}
              >
                <RefreshCw className="mr-2 h-4 w-4" />
                {catalog.isFetching ? "Checking..." : "Refresh requirements"}
              </Button>
            </div>
            {!!blockers.length && (
              <ul className="list-disc space-y-2 pl-5">
                {blockers.map((message) => (
                  <li key={message}>{message}</li>
                ))}
              </ul>
            )}
            {catalog.error && <p role="alert">{catalog.error.message}</p>}
            {!blockers.length && !catalog.isError && (
              <p>
                Submit the form to queue verification. The private build worker
                must be running to process it.
              </p>
            )}
            {builder &&
              !builder.signing_ready &&
              !selectedProduct?.auto_issue && (
                <p className="text-muted-foreground">
                  Packaging can run without a signing key. A key will be needed
                  when you issue the client's licence.
                </p>
              )}
            {!!blockers.length && (
              <details>
                <summary className="cursor-pointer font-medium">
                  Build host setup instructions
                </summary>
                <ol className="mt-2 list-decimal space-y-2 pl-5">
                  <li>
                    Use a reviewed, committed source revision in a clean
                    checkout with the build dependencies installed.
                  </li>
                  <li>
                    Enable <code>SL_PRODUCT_BUILDER_ENABLED=true</code> on the
                    private build host and restart its backend.
                  </li>
                  <li>
                    Run{" "}
                    <code>python backend/manage.py product_release_worker</code>{" "}
                    on that host to process queued builds.
                  </li>
                  {selectedProduct?.auto_issue && (
                    <li>
                      Configure the private licence signing key for automatic
                      issuance.
                    </li>
                  )}
                  <li>
                    Select Refresh requirements here after setup. Your form
                    entries stay in place.
                  </li>
                </ol>
              </details>
            )}
          </section>
          <div>
            <Label htmlFor="build-version">New release version</Label>
            <Input
              id="build-version"
              placeholder="1.1.0"
              maxLength={80}
              value={form.version}
              aria-invalid={!!form.version && !validVersion}
              onChange={(e) =>
                setForm({ ...form, version: e.target.value.trim() })
              }
            />
            {!!form.version && !validVersion && (
              <p className="mt-1 text-xs text-destructive">
                Start with a letter or number; use only letters, numbers, dots,
                hyphens and underscores.
              </p>
            )}
          </div>
          <div>
            <Label htmlFor="build-tenant">Client organization</Label>
            <SearchableSelect
              id="build-tenant"
              label="Client organization"
              value={form.tenant}
              placeholder="Select organization"
              loading={tenants.isFetching}
              onChange={(value) => setForm({ ...form, tenant: value })}
              options={(tenants.data ?? []).map((t) => ({
                value: String(t.id),
                label: t.name,
              }))}
            />
            {!tenants.isFetching &&
              !tenants.isError &&
              !tenants.data?.length && (
                <p className="mt-1 text-sm text-muted-foreground">
                  No active client organizations are available. Activate a
                  client organization before generating its package.
                </p>
              )}
          </div>
          <div>
            <Label htmlFor="build-notes">Release notes</Label>
            <textarea
              id="build-notes"
              maxLength={6000}
              value={form.release_notes}
              onChange={(event) =>
                setForm({ ...form, release_notes: event.target.value })
              }
              className="mt-1 min-h-24 w-full rounded border bg-background p-2 text-sm"
              placeholder="What changed, migration requirements, expected downtime and any required configuration."
            />
            <p className="mt-1 text-xs text-muted-foreground">
              After verification, publish the release separately to make it
              available to compatible licensed clients.
            </p>
          </div>
          <div>
            <Label htmlFor="build-deployment">Client deployment UUID</Label>
            <div className="flex gap-2">
              <Input
                id="build-deployment"
                value={form.deployment_id}
                aria-invalid={!!form.deployment_id && !validDeployment}
                onChange={(e) =>
                  setForm({ ...form, deployment_id: e.target.value.trim() })
                }
              />
              <Button
                variant="outline"
                aria-label="Generate new deployment UUID"
                onClick={() =>
                  setForm({ ...form, deployment_id: crypto.randomUUID() })
                }
              >
                New UUID
              </Button>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              Reuse the installation's UUID for updates. Generate a new UUID for
              a new installation.
            </p>
            {!!form.deployment_id && !validDeployment && (
              <p className="mt-1 text-xs text-destructive">
                Enter a valid deployment UUID, or select New UUID for a new
                installation.
              </p>
            )}
          </div>
          {tenants.error && (
            <div role="alert" className="space-y-2 text-sm">
              <p>{tenants.error.message}</p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => tenants.refetch()}
                disabled={tenants.isFetching}
              >
                Retry organizations
              </Button>
            </div>
          )}
          {mutation.error && (
            <p role="alert" className="text-sm text-destructive">
              {mutation.error.message}
            </p>
          )}
          {!!queueIssues.length && !mutation.isPending && (
            <div
              id="build-queue-issues"
              role="status"
              className="space-y-2 rounded border p-3 text-sm"
            >
              <p className="font-medium">Before you can queue this build:</p>
              <ul className="list-disc space-y-1 pl-5">
                {queueIssues.map((message) => (
                  <li key={message}>{message}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button
            variant="outline"
            onClick={onClose}
            disabled={mutation.isPending}
          >
            Back
          </Button>
          <Button
            disabled={!canQueue}
            aria-describedby={
              queueIssues.length ? "build-queue-issues" : undefined
            }
            onClick={() => canQueue && mutation.mutate()}
          >
            {mutation.isPending ? "Queueing build..." : "Queue verified build"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function Products() {
  const { token } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [editor, setEditor] = useState<Product | null | undefined>();
  const [queue, setQueue] = useState<Product | null | undefined>();
  const [tab, setTab] = useState("products");
  const [releasePage, setReleasePage] = useState(1);
  const [licensePage, setLicensePage] = useState(1);
  const [activation, setActivation] = useState<Activation | null>(null);
  const [issuedLicence, setIssuedLicence] = useState<Entitlement | null>(null);
  const [publication, setPublication] = useState<Release | null>(null);
  const [releaseNotes, setReleaseNotes] = useState("");
  const [confirm, setConfirm] = useState<{
    entitlement: Entitlement;
    action: "renew" | "revoke" | "policy";
    operationId: string;
  } | null>(null);
  const catalog = useQuery({
    queryKey: ["product-catalog"],
    queryFn: () => api<Catalog>(token!, "/product-catalog/"),
    enabled: !!token,
  });
  const products = useQuery({
    queryKey: ["product-definitions"],
    queryFn: () => api<Product[]>(token!, "/product-definitions/"),
    enabled: !!token,
  });
  const releases = useQuery({
    queryKey: ["product-releases", releasePage],
    queryFn: () =>
      api<Page<Release>>(token!, `/product-releases/?page=${releasePage}`),
    enabled: !!token,
    refetchInterval: 10000,
  });
  const licenses = useQuery({
    queryKey: ["product-entitlements", licensePage],
    queryFn: () =>
      api<Page<Entitlement>>(
        token!,
        `/product-entitlements/?page=${licensePage}`,
      ),
    enabled: !!token,
    refetchInterval: 30000,
  });
  const refresh = () => {
    for (const key of [
      "product-catalog",
      "product-definitions",
      "product-releases",
      "product-entitlements",
    ])
      qc.invalidateQueries({ queryKey: [key] });
  };
  const action = useMutation({
    mutationFn: async ({ path, data }: { path: string; data?: unknown }) =>
      api<Activation | Entitlement>(token!, path, "POST", data ?? {}),
    onSuccess: (data) => {
      if ("certificate" in data) setActivation(data);
      else
        setIssuedLicence((current) =>
          current?.id === data.id ? data : current,
        );
      refresh();
      setConfirm(null);
    },
    onError: (error: Error) =>
      toast({
        title: "Action could not be completed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const issueLicense = useMutation({
    mutationFn: (release: Release) =>
      release.licence
        ? api<Entitlement>(
            token!,
            `/product-entitlements/${release.licence.id}/`,
          )
        : api<Entitlement>(
            token!,
            `/product-releases/${release.id}/issue-license/`,
            "POST",
            {},
          ),
    onSuccess: (entitlement, release) => {
      setIssuedLicence(entitlement);
      setLicensePage(1);
      setTab("licenses");
      refresh();
      toast({
        title: release.licence
          ? "Licence details opened"
          : "Annual licence ready",
        description:
          "The licence is available below. Repeating issuance does not renew or extend it.",
      });
    },
    onError: (error: Error, release) =>
      toast({
        title: release.licence
          ? "Licence could not be opened"
          : "Licence could not be issued",
        description: error.message,
        variant: "destructive",
      }),
  });
  const publishRelease = useMutation({
    mutationFn: (publish: boolean) =>
      api(token!, `/product-releases/${publication!.id}/publication/`, "POST", {
        publish,
        release_notes: releaseNotes,
      }),
    onSuccess: (_, publish) => {
      refresh();
      setPublication(null);
      toast({
        title: publish ? "Update published for clients" : "Update withdrawn",
        description: publish
          ? "Compatible licensed installations can discover this version. Their administrator must approve the download and arrange installation."
          : "This version is no longer offered for online updates.",
      });
    },
    onError: (error: Error) =>
      toast({
        title: "Publication failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const download = useMutation({
    mutationFn: async (release: Release) => {
      const response = await fetch(
        `${base}/product-releases/${release.id}/download/`,
        { headers: { Authorization: `Token ${token}` } },
      );
      if (!response.ok)
        throw new Error(
          "The archive is unavailable or failed its integrity check.",
        );
      saveBlob(await response.blob(), `product-${release.version}.zip`);
    },
    onError: (error: Error) =>
      toast({
        title: "Download failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const error =
    catalog.error || products.error || releases.error || licenses.error;
  const builder = catalog.data?.builder;
  return (
    <div className="space-y-5">
      <div>
        <ERPPageTitle className="text-2xl font-semibold">
          Products & distribution
        </ERPPageTitle>
        <p className="text-sm text-muted-foreground">
          Compose products, generate verified packages and control annual client
          licences.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() => setEditor(null)}
          disabled={
            products.isError ||
            catalog.isError ||
            products.isLoading ||
            catalog.isLoading
          }
        >
          <Plus className="mr-2 h-4 w-4" />
          Create product
        </Button>
        <Button
          variant="outline"
          onClick={() => setQueue(null)}
          disabled={
            !products.data?.length || products.isError || products.isLoading
          }
        >
          <Package className="mr-2 h-4 w-4" />
          Generate package
        </Button>
        <Button variant="ghost" onClick={refresh}>
          <RefreshCw className="mr-2 h-4 w-4" />
          Refresh
        </Button>
      </div>
      <div className="rounded border p-3 text-sm space-y-1">
        <p>
          Build runner:{" "}
          {!builder
            ? "status unavailable"
            : builder.enabled
              ? "enabled; start the private worker to process queued builds"
              : "requires operator setup"}
          . Source:{" "}
          {!builder
            ? "status unavailable"
            : builder.clean
              ? builder.revision.slice(0, 12)
              : "commit source changes before releasing"}
          . Signing key:{" "}
          {!builder
            ? "status unavailable"
            : builder.signing_ready
              ? "configured"
              : "requires operator setup"}
          .
        </p>
        <p className="text-muted-foreground">
          Modules ready confirms that the module selection supports packaging.
          Open Generate package to review build requirements. EDRMS and the full
          ERP suite are supported profiles; other combinations require isolation
          checks before release.
        </p>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error.message}
        </p>
      )}
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="products">Products</TabsTrigger>
          <TabsTrigger value="releases">Releases</TabsTrigger>
          <TabsTrigger value="licenses">Annual licences</TabsTrigger>
        </TabsList>
        <TabsContent value="products">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Product</TableHead>
                <TableHead>Included modules</TableHead>
                <TableHead>Readiness</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {products.data?.map((p) => (
                <TableRow key={p.id}>
                  <TableCell>
                    <p className="font-medium">{p.name}</p>
                    <p className="text-xs text-muted-foreground">{p.code}</p>
                  </TableCell>
                  <TableCell className="max-w-md whitespace-normal">
                    {p.resolved.modules.join(", ")}
                  </TableCell>
                  <TableCell>
                    <Badge variant={p.resolved.ready ? "default" : "secondary"}>
                      {p.resolved.ready
                        ? "Modules ready"
                        : "Isolation required"}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setEditor(p)}
                      >
                        Configure
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setQueue(p)}
                        aria-label={`Generate package for ${p.name}`}
                      >
                        <Package className="mr-2 h-4 w-4" />
                        Generate package
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
              {!products.isLoading && !products.data?.length && (
                <TableRow>
                  <TableCell colSpan={4}>
                    {products.isError
                      ? "Products could not be loaded. Resolve the error above, then select Refresh."
                      : "Create a product to choose its modules and licence policy."}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </TabsContent>
        <TabsContent value="releases">
          <p className="my-3 text-xs text-muted-foreground">
            Each release retains its module selection, licence defaults and
            source revision. Issue licence creates the annual entitlement for
            this client installation. View licence opens an existing
            entitlement; issuance never extends its expiry.
          </p>
          <Table server paginate={false}>
            <TableHeader>
              <TableRow>
                <TableHead>Release</TableHead>
                <TableHead>Client</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {releases.data?.results.map((r) => (
                <TableRow key={r.id}>
                  <TableCell>
                    <p className="font-medium">
                      {r.product_name} · {r.version}
                    </p>
                    <p className="text-xs font-mono">
                      {r.source_revision.slice(0, 12)}
                    </p>
                  </TableCell>
                  <TableCell>
                    {r.tenant_name}
                    <p className="max-w-48 break-all text-xs text-muted-foreground">
                      {r.deployment_id}
                    </p>
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">{r.status}</Badge>
                    {r.published_at && (
                      <p className="mt-1 text-xs">Published for updates</p>
                    )}
                    {r.failure && (
                      <p className="mt-1 max-w-sm whitespace-normal text-xs text-destructive">
                        {r.failure}
                      </p>
                    )}
                  </TableCell>
                  <TableCell>
                    {r.status === "succeeded" && (
                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={download.isPending}
                          onClick={() => download.mutate(r)}
                        >
                          <Download className="mr-1 h-3 w-3" />
                          ZIP
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={issueLicense.isPending}
                          onClick={() => issueLicense.mutate(r)}
                        >
                          {issueLicense.isPending &&
                          issueLicense.variables?.id === r.id
                            ? "Loading licence..."
                            : r.licence
                              ? "View licence"
                              : "Issue licence"}
                        </Button>
                        {r.licence && (
                          <span className="self-center text-xs text-muted-foreground">
                            Licence {r.licence.status}
                          </span>
                        )}
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setPublication(r);
                            setReleaseNotes(r.release_notes || "");
                          }}
                        >
                          {r.published_at
                            ? "Update publication"
                            : "Publish update"}
                        </Button>
                      </div>
                    )}
                  </TableCell>
                </TableRow>
              ))}
              {!releases.isLoading && !releases.data?.results.length && (
                <TableRow>
                  <TableCell colSpan={4}>
                    {releases.isError
                      ? "Releases could not be loaded. Select Refresh after resolving the error."
                      : "No packages have been queued."}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
          <PageButtons
            page={releasePage}
            data={releases.data}
            pending={releases.isFetching}
            onPage={setReleasePage}
          />
        </TabsContent>
        <TabsContent value="licenses">
          <p className="my-3 text-xs text-muted-foreground">
            Online clients must refresh regularly. Offline revocation takes
            effect on their next check or signed expiry.
          </p>
          {issuedLicence && (
            <div
              role="status"
              className="my-3 space-y-2 rounded border p-3 text-sm"
            >
              <p>
                {issuedLicence.product_name} — {issuedLicence.tenant_name}:
                licence {issuedLicence.license_status}, annual expiry{" "}
                {new Date(issuedLicence.expiry_date).toLocaleDateString()}.
                Issuing again keeps the existing expiry. Use Renew one year to
                extend it.
              </p>
              <Button
                size="sm"
                variant="outline"
                disabled={
                  action.isPending || issuedLicence.license_status !== "active"
                }
                onClick={() =>
                  action.mutate({
                    path: `/product-entitlements/${issuedLicence.id}/certificate/`,
                  })
                }
              >
                Open activation settings
              </Button>
            </div>
          )}
          <Table server paginate={false}>
            <TableHeader>
              <TableRow>
                <TableHead>Product / client</TableHead>
                <TableHead>Annual expiry</TableHead>
                <TableHead>Policy</TableHead>
                <TableHead>Reported installation</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {licenses.data?.results.map((l) => (
                <TableRow key={l.id}>
                  <TableCell>
                    {l.product_name}
                    <p className="text-xs text-muted-foreground">
                      {l.tenant_name}
                    </p>
                    <p className="max-w-48 break-all font-mono text-xs">
                      {l.deployment_id}
                    </p>
                  </TableCell>
                  <TableCell>
                    {new Date(l.expiry_date).toLocaleDateString()}
                    <p>
                      <Badge variant="secondary">{l.license_status}</Badge>
                    </p>
                  </TableCell>
                  <TableCell>
                    {l.validation_mode}
                    <p className="text-xs">{l.renewal_mode} renewal</p>
                  </TableCell>
                  <TableCell>
                    <p>
                      {l.reported_version
                        ? `Version ${l.reported_version}`
                        : "Not reported"}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {l.last_update_check_at
                        ? `Last check: ${new Date(l.last_update_check_at).toLocaleString()}`
                        : "No update check received"}
                    </p>
                  </TableCell>
                  <TableCell>
                    <div className="flex max-w-sm flex-wrap gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={
                          action.isPending || l.license_status !== "active"
                        }
                        onClick={() =>
                          action.mutate({
                            path: `/product-entitlements/${l.id}/certificate/`,
                          })
                        }
                      >
                        Activation
                      </Button>
                      {l.license_status !== "revoked" && (
                        <>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={action.isPending}
                            onClick={() =>
                              setConfirm({
                                entitlement: l,
                                action: "renew",
                                operationId: crypto.randomUUID(),
                              })
                            }
                          >
                            Renew one year
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={action.isPending}
                            onClick={() =>
                              setConfirm({
                                entitlement: l,
                                action: "policy",
                                operationId: crypto.randomUUID(),
                              })
                            }
                          >
                            {l.renewal_mode === "automatic"
                              ? "Use manual renewal"
                              : "Enable auto renewal"}
                          </Button>
                          <Button
                            size="sm"
                            variant="destructive"
                            disabled={action.isPending}
                            onClick={() =>
                              setConfirm({
                                entitlement: l,
                                action: "revoke",
                                operationId: crypto.randomUUID(),
                              })
                            }
                          >
                            Revoke
                          </Button>
                        </>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
              {!licenses.isLoading && !licenses.data?.results.length && (
                <TableRow>
                  <TableCell colSpan={5}>
                    {licenses.isError
                      ? "Licences could not be loaded. Select Refresh after resolving the error."
                      : "Verified releases can be issued annual licences."}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
          <PageButtons
            page={licensePage}
            data={licenses.data}
            pending={licenses.isFetching}
            onPage={setLicensePage}
          />
        </TabsContent>
      </Tabs>
      <Dialog
        open={!!publication}
        onOpenChange={(open) =>
          !open && !publishRelease.isPending && setPublication(null)
        }
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Publish a client update</DialogTitle>
          </DialogHeader>
          <p className="text-sm">
            Version {publication?.version} becomes available to all licensed
            installations of this product with the same profile and modules. It
            does not install itself or extend a licence. Review upgrade testing
            and backup instructions before publishing.
          </p>
          <Label htmlFor="publication-notes">
            Release notes and installation requirements
          </Label>
          <textarea
            id="publication-notes"
            value={releaseNotes}
            maxLength={6000}
            onChange={(event) => setReleaseNotes(event.target.value)}
            className="min-h-40 rounded border bg-background p-2 text-sm"
          />
          <DialogFooter>
            <Button
              variant="outline"
              disabled={publishRelease.isPending}
              onClick={() => setPublication(null)}
            >
              Back
            </Button>
            {publication?.published_at && (
              <Button
                variant="outline"
                disabled={publishRelease.isPending}
                onClick={() => publishRelease.mutate(false)}
              >
                Withdraw update
              </Button>
            )}
            <Button
              disabled={!releaseNotes.trim() || publishRelease.isPending}
              onClick={() => publishRelease.mutate(true)}
            >
              {publishRelease.isPending ? "Saving..." : "Publish for clients"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {editor !== undefined && (
        <ProductEditor product={editor} onClose={() => setEditor(undefined)} />
      )}
      {queue !== undefined && (
        <QueueBuild
          products={products.data ?? []}
          initialProduct={queue}
          onClose={() => setQueue(undefined)}
          onQueued={() => setTab("releases")}
        />
      )}
      <Dialog
        open={!!activation}
        onOpenChange={(open) => !open && setActivation(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Configure this client installation</DialogTitle>
          </DialogHeader>
          <p className="text-sm">
            Save these settings privately in the client’s environment. Pin the
            public key through your trusted deployment process. Download the
            certificate and import it with{" "}
            <code>
              python backend/manage.py refresh_product_license --certificate
              client.license
            </code>
            .
          </p>
          <textarea
            readOnly
            aria-label="Client licence settings"
            className="h-48 rounded border bg-muted p-2 font-mono text-xs"
            value={
              activation
                ? `SL_DEPLOYMENT_ID=${activation.deployment_id}\nSL_PRODUCT_LICENSE_REQUIRED=true\nSL_LICENSE_AUTO_REFRESH=${activation.validation_mode === "online"}\nSL_PRODUCT_UPDATE_CHECKS=${activation.validation_mode === "online"}\nSL_LICENSE_PUBLIC_KEY=${activation.public_key}\nSL_LICENSE_KEY=${activation.license_key}\nSL_LICENSE_AUTHORITY_URL=https://your-saas.example`
                : ""
            }
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setActivation(null)}>
              Back
            </Button>
            <Button
              onClick={() =>
                activation &&
                saveBlob(
                  new Blob([activation.certificate + "\n"], {
                    type: "text/plain",
                  }),
                  "client.license",
                )
              }
            >
              Download certificate
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <AlertDialog
        open={!!confirm}
        onOpenChange={(open) => !open && !action.isPending && setConfirm(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirm?.action === "renew"
                ? "Extend this licence by one year?"
                : confirm?.action === "revoke"
                  ? "Revoke this client licence?"
                  : "Change renewal policy?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirm?.entitlement.tenant_name}.{" "}
              {confirm?.action === "policy"
                ? "Automatic renewal extends access annually without checking payment. Manual renewal requires your approval."
                : confirm?.action === "revoke"
                  ? "Future authority checks will fail. Previously issued certificates remain valid until refresh or their signed expiry."
                  : "The extension starts from the current expiry, or today if already expired."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={action.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              disabled={action.isPending}
              onClick={(e) => {
                e.preventDefault();
                if (confirm)
                  action.mutate({
                    path: `/product-entitlements/${confirm.entitlement.id}/${confirm.action}/`,
                    data:
                      confirm.action === "renew"
                        ? { operation_id: confirm.operationId }
                        : confirm.action === "policy"
                          ? {
                              renewal_mode:
                                confirm.entitlement.renewal_mode === "manual"
                                  ? "automatic"
                                  : "manual",
                            }
                          : {},
                  });
              }}
            >
              Confirm
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
