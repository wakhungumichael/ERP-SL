/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation } from 'wouter';
import { useCreateTransaction, getListTransactionsQueryKey } from '@workspace/api-client-react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/context/use-auth';
import { ERP_BRANCHES_QUERY_KEY, fetchErpBranches } from '@/lib/branches';
import { useToast } from '@/hooks/use-toast';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import LiveIndicator from '@/components/weighbridge/live-indicator';
import { Camera, Check, ChevronsUpDown, Loader2, Package, Paperclip, Plus, RefreshCw, ScanLine, Scale, Search, Trash2, Truck, UserRound, WifiOff } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ERPPageHeader } from '@/components/erp/workspace/workspace-ui';
import { hasPermission } from '@/lib/permissions';
import { apiErrorFromResponse, formatApiError } from '@/lib/api-errors';
import { InlineFormError, FormErrorSummary } from '@/components/erp/forms/form-errors';
import { useFormErrors } from '@/hooks/use-form-errors';

type RouteFlow = 'first' | 'second';

type OperationType = {
  id: number;
  name: string;
  flow_kind: string;
  legacy_weight_type: string;
  is_active: boolean;
  is_default?: boolean;
};

type CameraPreview = {
  id: number;
  name: string;
  camera_type: string;
  available: boolean;
  image_data_url: string | null;
};

type PlateRecognition = {
  detected: boolean;
  plate: string;
  confidence: number;
  matched: boolean;
  vehicle: any | null;
  message: string;
};

type WorkflowContextDefaults = {
  item_id: number | null;
  vehicle_type_id: number | null;
  destination: string;
  driver_name: string;
  driver_phone: string;
};

type WorkflowContextOpenTransaction = {
  id: number;
  status: string;
  flow_kind: string;
  weight_type: string;
  operation_type_name: string;
  message?: string;
  payment_status?: string;
  payment_mode?: string;
};

type WorkflowContextPayload = {
  has_pending_first_weight?: boolean;
  first_weight_transaction?: any;
  customer_name?: string;
  message?: string;
  latest_transaction_defaults?: WorkflowContextDefaults | null;
  open_transactions?: WorkflowContextOpenTransaction[];
  first_weight_blocker?: WorkflowContextOpenTransaction | null;
};

const MANUAL_EVIDENCE_MAX_BYTES = 8 * 1024 * 1024;
const MANUAL_EVIDENCE_TYPES = ['image/jpeg', 'image/png', 'application/pdf'];

function readManualEvidence(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!MANUAL_EVIDENCE_TYPES.includes(file.type)) {
      reject(new Error('Choose a JPEG, PNG, or PDF evidence file.'));
      return;
    }
    if (file.size > MANUAL_EVIDENCE_MAX_BYTES) {
      reject(new Error('Evidence must be 8 MB or smaller.'));
      return;
    }
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('The evidence file could not be read.'));
    reader.onload = () => resolve(String(reader.result || ''));
    reader.readAsDataURL(file);
  });
}

function authHeaders() {
  const token = localStorage.getItem('sl-erp-token');
  return { Authorization: `Token ${token}` };
}

function SearchSelect({
  value,
  onChange,
  placeholder,
  searchPlaceholder,
  emptyLabel,
  disabled,
  options,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  searchPlaceholder: string;
  emptyLabel: string;
  disabled?: boolean;
  options: Array<{ value: string; label: string; meta?: string }>;
}) {
  const [open, setOpen] = useState(false);
  const selected = options.find((option) => option.value === value);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button type="button" variant="outline" role="combobox" aria-expanded={open} disabled={disabled} className="w-full justify-between font-normal">
          <span className={cn('truncate', !selected && 'text-muted-foreground')}>
            {selected?.label ?? placeholder}
          </span>
          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-[var(--radix-popover-trigger-width)] p-0" align="start">
        <Command>
          <CommandInput placeholder={searchPlaceholder} />
          <CommandList className="max-h-[min(20rem,50vh)]">
            <CommandEmpty>{emptyLabel}</CommandEmpty>
            <CommandGroup>
              {options.map((option) => (
                <CommandItem
                  key={option.value}
                  value={`${option.value} ${option.label} ${option.meta ?? ''}`}
                  onSelect={() => {
                    onChange(option.value);
                    setOpen(false);
                  }}
                  className="flex items-start justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="truncate">{option.label}</div>
                    {option.meta ? <div className="truncate text-xs text-muted-foreground">{option.meta}</div> : null}
                  </div>
                  <Check className={cn('h-4 w-4 shrink-0', value === option.value ? 'opacity-100' : 'opacity-0')} />
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}

function CameraPanel({
  branchId,
  snapshotVersion,
  capturedImage,
  onRefresh,
  onCaptureImage,
  onClearImage,
  onRecognizePlate,
  isRecognizingPlate,
  plateRecognition,
}: {
  branchId: string;
  snapshotVersion: number;
  capturedImage: string | null;
  onRefresh: () => void;
  onCaptureImage: (image: string) => void;
  onClearImage: () => void;
  onRecognizePlate: (image: string) => void;
  isRecognizingPlate: boolean;
  plateRecognition: PlateRecognition | null;
}) {
  const [selectedCameraId, setSelectedCameraId] = useState('');
  const { data, isLoading, isFetching } = useQuery({
    queryKey: ['wb-camera-preview', branchId, snapshotVersion],
    enabled: !!branchId,
    queryFn: async () => {
      const res = await fetch(`/api/commercial-weighbridge/camera-configs/preview/?branch_id=${branchId}`, {
        headers: authHeaders(),
      });
      if (!res.ok) throw new Error('Failed to load camera previews');
      return res.json() as Promise<{ results: CameraPreview[] }>;
    },
  });

  const previews = data?.results ?? [];
  const selectedCamera = previews.find((camera) => String(camera.id) === selectedCameraId) ?? previews[0];
  const liveImage = selectedCamera?.image_data_url ?? null;
  const displayImage = capturedImage ?? liveImage;

  return (
    <Card className="flex h-full flex-col overflow-hidden border-primary/20 shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between border-b border-primary/15 bg-primary/5 px-4 py-3">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold">
          <Camera className="h-4 w-4" />
          {capturedImage ? 'Captured Image' : 'Camera View'}
        </CardTitle>
        {previews.length > 1 ? (
          <Select value={selectedCameraId || String(selectedCamera?.id ?? '')} onValueChange={setSelectedCameraId}>
            <SelectTrigger className="h-7 w-28 text-[11px]"><SelectValue /></SelectTrigger>
            <SelectContent>{previews.map((camera) => <SelectItem key={camera.id} value={String(camera.id)}>{camera.name}</SelectItem>)}</SelectContent>
          </Select>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-1 flex-col p-3">
        {capturedImage ? (
          <div className="relative flex flex-1 overflow-hidden rounded-md border-2 border-emerald-500 bg-black">
            <img src={capturedImage} alt="Captured transaction" className="h-full min-h-0 w-full object-contain" />
            <Badge className="absolute right-2 top-2 border-0 bg-emerald-600 text-white hover:bg-emerald-600">Ready to save</Badge>
          </div>
        ) : !branchId ? (
          <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">
            Select a branch to load camera previews.
          </div>
        ) : isLoading ? (
          <div className="flex flex-1 items-center justify-center rounded-lg border px-4 py-8 text-center text-sm text-muted-foreground">Loading camera previews…</div>
        ) : previews.length === 0 ? (
          <div className="flex flex-1 items-center justify-center rounded-lg border px-4 py-8 text-center text-sm text-muted-foreground">No active cameras configured for this branch.</div>
        ) : (
          <div className="flex flex-1 overflow-hidden rounded-md border bg-black">
            {displayImage ? (
              <img src={displayImage} alt={selectedCamera.name} className="h-full min-h-0 w-full object-contain" />
            ) : (
              <div className="flex aspect-[16/8] items-center justify-center text-xs text-muted-foreground">Preview unavailable</div>
            )}
          </div>
        )}
        <div className="mt-2 flex flex-wrap items-center justify-end gap-2">
          {plateRecognition?.detected ? (
            <Badge variant="outline" className={cn('mr-auto font-mono', plateRecognition.matched ? 'border-emerald-400 text-emerald-700' : 'border-amber-400 text-amber-700')}>
              <ScanLine className="mr-1.5 h-3.5 w-3.5" />{plateRecognition.plate}
            </Badge>
          ) : null}
          {capturedImage ? (
            <Button type="button" size="sm" variant="ghost" className="h-7 px-2 text-xs text-destructive hover:text-destructive" onClick={onClearImage}>
              <Trash2 className="mr-1.5 h-3.5 w-3.5" />Remove
            </Button>
          ) : null}
          {capturedImage ? (
            <Button type="button" size="sm" variant="outline" className="h-7 px-2 text-xs" onClick={() => onRecognizePlate(capturedImage)} disabled={isRecognizingPlate}>
              {isRecognizingPlate ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <ScanLine className="mr-1.5 h-3.5 w-3.5" />}
              {isRecognizingPlate ? 'Reading plate…' : 'Detect plate'}
            </Button>
          ) : null}
          <Button type="button" size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={onRefresh} disabled={!branchId || isFetching}>
            <RefreshCw className={cn('mr-1.5 h-3.5 w-3.5', isFetching && 'animate-spin')} />Refresh
          </Button>
          <Button
            type="button"
            size="sm"
            className="h-8 px-3 text-xs"
            disabled={!liveImage}
            onClick={() => liveImage && onCaptureImage(liveImage)}
          >
            <Camera className="mr-1.5 h-3.5 w-3.5" />{capturedImage ? 'Retake image' : 'Capture image'}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function normalizeBranchId(value: unknown): string | null {
  if (value == null || value === '') return null;
  return String(value);
}

function extractAssignedBranchIds(user: Record<string, unknown> | null): string[] {
  if (!user) return [];

  const candidates = [
    user.branch_ids,
    user.assigned_branch_ids,
    user.branch_assignments,
    user.assigned_branches,
    user.branches,
  ];

  const values = candidates.flatMap((candidate) => {
    if (!Array.isArray(candidate)) return [];
    return candidate.map((entry: any) => normalizeBranchId(entry?.id ?? entry?.branch_id ?? entry)).filter(Boolean);
  });

  return Array.from(new Set(values)) as string[];
}

function extractAssignedBranchNames(user: Record<string, unknown> | null): string[] {
  if (!user) return [];
  const candidates = [user.assigned_branches, user.branches];
  return Array.from(new Set(candidates.flatMap((candidate) => {
    if (!Array.isArray(candidate)) return [];
    return candidate.map((entry: any) => String(entry?.name ?? '')).filter(Boolean);
  })));
}

export default function WeighmentEntryPage({ preferredFlow = 'first' }: { preferredFlow?: RouteFlow }) {
  const [, setLocation] = useLocation();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const create = useCreateTransaction();
  const customerErrors = useFormErrors();
  const vehicleErrors = useFormErrors();
  const itemErrors = useFormErrors();
  const transactionErrors = useFormErrors();
  const canAddCustomer = hasPermission(user as any, 'SL_Weighbridge.add_customer');
  const canAddVehicle = hasPermission(user as any, 'SL_Weighbridge.add_vehicle');
  const canAddItem = hasPermission(user as any, 'SL_Weighbridge.add_item');

  const [operationTypeId, setOperationTypeId] = useState('');
  const [branchId, setBranchId] = useState('');
  const [customerId, setCustomerId] = useState('');
  const [vehicleId, setVehicleId] = useState('');
  const [vehicleTypeId, setVehicleTypeId] = useState('');
  const [itemId, setItemId] = useState('');
  const [destination, setDestination] = useState('');
  const [manualMode, setManualMode] = useState(false);
  const [capturedWeight, setCapturedWeight] = useState<number | null>(null);
  const [manualWeight, setManualWeight] = useState('');
  const [weightReason, setWeightReason] = useState('');
  const [manualEvidence, setManualEvidence] = useState<{ name: string; dataUrl: string } | null>(null);
  const [driverName, setDriverName] = useState('');
  const [driverPhone, setDriverPhone] = useState('');
  const [prefillVehicleKey, setPrefillVehicleKey] = useState('');
  const [driverDetailsPrefilled, setDriverDetailsPrefilled] = useState(false);
  const [plateInput, setPlateInput] = useState('');
  const [selectedVehicle, setSelectedVehicle] = useState<any>(null);
  // Keeps a vehicle selected after a plate lookup, including when it is not in
  // the current dropdown page or the cashier bills a different (renter) customer.
  const [selectedFirstVehicle, setSelectedFirstVehicle] = useState<any>(null);
  const [showVehicleResults, setShowVehicleResults] = useState(false);
  const [snapshotVersion, setSnapshotVersion] = useState(0);
  const [capturedCameraImage, setCapturedCameraImage] = useState<string | null>(null);
  const [plateRecognition, setPlateRecognition] = useState<PlateRecognition | null>(null);
  const [isRecognizingPlate, setIsRecognizingPlate] = useState(false);
  const [customerOpen, setCustomerOpen] = useState(false);
  const [vehicleOpen, setVehicleOpen] = useState(false);
  const [itemOpen, setItemOpen] = useState(false);
  const [customerForm, setCustomerForm] = useState({ name: '', phone_number: '', email: '', address: '' });
  const [vehicleForm, setVehicleForm] = useState({ number_plate: '', vehicle_type: '' });
  const [itemForm, setItemForm] = useState({ name: '', description: '' });

  const fetchToken = () => localStorage.getItem('sl-erp-token') || '';
  const tenantId = (user as any)?.tenant_id as number | undefined;
  const userBranchId = String((user as any)?.branch_id ?? '');
  const userBranchName = String((user as any)?.branch_name ?? '');
  const assignedBranchIds = useMemo(() => extractAssignedBranchIds(user), [user]);
  const assignedBranchNames = useMemo(() => extractAssignedBranchNames(user), [user]);
  const operatorName = (user as any)?.full_name || (user as any)?.name || (user as any)?.username || '';

  const { data: branches } = useQuery({
    queryKey: ERP_BRANCHES_QUERY_KEY,
    queryFn: async () => fetchErpBranches(fetchToken()),
    staleTime: 0,
    refetchOnMount: 'always',
  });
  const { data: customers } = useQuery({
    queryKey: ['wb-customers-entry'],
    // A weighbridge operator must be able to search the entire tenant directory,
    // not only the first alphabetic page of customers.
    queryFn: async () => fetch('/api/commercial-weighbridge/customers/?page_size=1000&search=', { headers: authHeaders() }).then((res) => res.json()),
  });
  const { data: vehicleUseSettings } = useQuery({
    // Cashiers cannot read administrative tenant settings. This narrow,
    // read-only policy endpoint exposes only the flag needed at weighment time.
    queryKey: ['weighbridge-operational-policy', tenantId],
    queryFn: async () => {
      const response = await fetch('/api/commercial-weighbridge/operational-policy/', { headers: authHeaders() });
      if (!response.ok) throw new Error('Could not load vehicle-use settings.');
      return response.json();
    },
    enabled: Boolean(tenantId),
    staleTime: 0,
    refetchOnMount: 'always',
  });
  // Shared billing is opt-in: missing, stale, or malformed configuration must
  // never make vehicles available to a different customer.
  const allowSharedVehicles = vehicleUseSettings?.allow_shared_weighbridge_vehicles === true;
  const { data: vehicles } = useQuery({
    queryKey: ['wb-vehicles-entry', customerId, allowSharedVehicles],
    queryFn: async () => {
      const query = allowSharedVehicles
        ? 'page_size=200'
        : `customer_id=${encodeURIComponent(customerId)}&page_size=200`;
      return fetch(`/api/commercial-weighbridge/vehicles/?${query}`, { headers: authHeaders() }).then((res) => res.json());
    },
    enabled: allowSharedVehicles || !!customerId,
  });
  const { data: vehicleSearchResults, isFetching: searchingVehicles } = useQuery({
    queryKey: ['wb-vehicle-search-entry', plateInput],
    queryFn: async () => fetch(`/api/commercial-weighbridge/vehicles/?search=${encodeURIComponent(plateInput)}`, { headers: authHeaders() }).then((res) => res.json()),
    enabled: plateInput.trim().length >= 2,
    staleTime: 30_000,
  });
  const { data: vehicleTypesRaw } = useQuery({
    queryKey: ['wb-vehicle-types-entry'],
    queryFn: async () => fetch('/api/commercial-weighbridge/vehicle-types/', { headers: authHeaders() }).then((res) => res.json()),
  });
  const { data: operationTypesRaw } = useQuery({
    queryKey: ['wb-operation-types-entry'],
    queryFn: async () => fetch('/api/commercial-weighbridge/weighing-operation-types/', { headers: authHeaders() }).then((res) => res.json()),
  });

  const branchList = Array.isArray(branches) ? branches : [];
  const selectableBranchList = useMemo(() => {
    if (assignedBranchIds.length > 0 || assignedBranchNames.length > 0) {
      return branchList.filter((branch: any) => (
        assignedBranchIds.includes(String(branch.id)) || assignedBranchNames.includes(branch.name)
      ));
    }
    if (userBranchId) {
      const primaryBranch = branchList.find((branch: any) => String(branch.id) === userBranchId);
      if (primaryBranch) return [primaryBranch];
    }
    return branchList;
  }, [assignedBranchIds, assignedBranchNames, branchList, userBranchId]);
  const customerList = Array.isArray(customers) ? customers : (customers as any)?.results ?? [];
  const vehicleList = Array.isArray(vehicles) ? vehicles : (vehicles as any)?.results ?? [];
  const searchedVehicles = Array.isArray(vehicleSearchResults) ? vehicleSearchResults : (vehicleSearchResults as any)?.results ?? [];
  const vehicleTypeList = Array.isArray(vehicleTypesRaw) ? vehicleTypesRaw : (vehicleTypesRaw as any)?.results ?? [];
  const operationTypeList: OperationType[] = Array.from(
    (Array.isArray(operationTypesRaw) ? operationTypesRaw : (operationTypesRaw as any)?.results ?? [])
      .filter((row: any) => row.is_active)
      .reduce((unique: Map<string, OperationType>, row: OperationType) => {
        const existing = unique.get(row.flow_kind);
        // The API prevents duplicate workflows. This shields operators from
        // historical duplicate data until the migration repairs it.
        if (!existing || (!existing.is_default && row.is_default)) unique.set(row.flow_kind, row);
        return unique;
      }, new Map<string, OperationType>())
      .values(),
  );
  const selectedOperation = operationTypeList.find((row) => String(row.id) === operationTypeId) ?? null;
  const isSecondFlow = selectedOperation?.flow_kind === 'second';
  const activeVehicleId = isSecondFlow ? selectedVehicle?.id ?? null : (vehicleId ? parseInt(vehicleId, 10) : null);
  const { data: workflowContext, isLoading: loadingWorkflow } = useQuery<WorkflowContextPayload>({
    queryKey: ['wb-workflow-context-entry', activeVehicleId],
    queryFn: async () => {
      const res = await fetch(`/api/commercial-weighbridge/transactions/workflow-context/?vehicle_id=${activeVehicleId}`, {
        headers: authHeaders(),
      });
      if (!res.ok) throw new Error('Failed to load workflow context');
      return res.json() as Promise<WorkflowContextPayload>;
    },
    enabled: !!activeVehicleId,
  });
  const firstTransaction = workflowContext?.first_weight_transaction;
  const selectedFlowKind = selectedOperation?.flow_kind ?? preferredFlow;
  const openTransactions = workflowContext?.open_transactions ?? [];
  const currentFlowOpenTransaction = openTransactions.find((row) => row.flow_kind === selectedFlowKind) ?? null;
  const duplicateOpenFirstWeight = !isSecondFlow && selectedFlowKind === 'first' ? workflowContext?.first_weight_blocker ?? currentFlowOpenTransaction : null;
  const duplicateOpenSecondWeight = isSecondFlow && currentFlowOpenTransaction && currentFlowOpenTransaction.id !== firstTransaction?.id
    ? currentFlowOpenTransaction
    : null;
  const hasDuplicateOpenTransaction = Boolean(duplicateOpenFirstWeight || duplicateOpenSecondWeight);
  // A second weighing inherits the branch of its paired first weighing. Until
  // a plate is selected, keep the operator's default branch active so the
  // indicator and camera do not show an unnecessary "Select branch" state.
  const effectiveBranchId = isSecondFlow ? String(firstTransaction?.branch ?? branchId) : branchId;
  const selectedBranchName = branchList.find((branch: any) => String(branch.id) === effectiveBranchId)?.name ?? '';
  const effectiveBranchName = isSecondFlow
    ? firstTransaction?.branch_name ?? selectedBranchName
    : selectedBranchName;
  const { data: items } = useQuery({
    queryKey: ['wb-items-entry', effectiveBranchId],
    queryFn: async () => fetch(`/api/commercial-weighbridge/items/?picker=1&branch_id=${encodeURIComponent(effectiveBranchId)}`, { headers: authHeaders() }).then((res) => res.json()),
    enabled: !!effectiveBranchId,
  });
  const itemList = Array.isArray(items) ? items : (items as any)?.results ?? [];
  const effectiveWeight = manualMode ? (parseInt(manualWeight, 10) || null) : capturedWeight;
  const shouldShowBranchSelector = selectableBranchList.length > 1;
  const netWeight = isSecondFlow && firstTransaction && effectiveWeight
    ? Math.abs(Number(firstTransaction.gross_weight || 0) - Number(effectiveWeight))
    : null;

  useEffect(() => {
    if (branchId || selectableBranchList.length === 0) return;
    const preferredBranch = selectableBranchList.find((branch: any) => (
      String(branch.id) === userBranchId || branch.name === userBranchName
    ));
    if (preferredBranch) {
      setBranchId(String(preferredBranch.id));
      return;
    }
    if (selectableBranchList.length >= 1) {
      setBranchId(String(selectableBranchList[0].id));
    }
  }, [branchId, selectableBranchList, userBranchId, userBranchName]);

  useEffect(() => {
    if (!branchId) return;
    if (isSecondFlow) return;
    if (selectableBranchList.length === 0) return;
    if (!selectableBranchList.some((branch: any) => String(branch.id) === branchId)) {
      setBranchId(String(selectableBranchList[0].id));
    }
  }, [branchId, isSecondFlow, selectableBranchList]);

  useEffect(() => {
    if (operationTypeId || operationTypeList.length === 0) return;
    const preferred = operationTypeList.find((row) => row.flow_kind === preferredFlow)
      ?? operationTypeList.find((row) => row.flow_kind === 'first')
      ?? operationTypeList[0];
    if (preferred) setOperationTypeId(String(preferred.id));
  }, [operationTypeId, operationTypeList, preferredFlow]);

  useEffect(() => {
    setCapturedWeight(null);
    setManualWeight('');
    setWeightReason('');
    setManualEvidence(null);
    setCapturedCameraImage(null);
    setPlateRecognition(null);
  }, [operationTypeId]);

  useEffect(() => {
    setCapturedCameraImage(null);
    setPlateRecognition(null);
  }, [effectiveBranchId]);

  useEffect(() => {
    if (!activeVehicleId || !workflowContext) return;

    if (isSecondFlow && !firstTransaction) return;
    const activePrefillKey = isSecondFlow
      ? `second:${activeVehicleId}:${firstTransaction.id}`
      : `first:${activeVehicleId}`;
    if (prefillVehicleKey === activePrefillKey) return;

    const defaults = workflowContext.latest_transaction_defaults;
    const sourceItemId = isSecondFlow ? firstTransaction.item : defaults?.item_id;
    setItemId(sourceItemId ? String(sourceItemId) : '');
    setDestination((isSecondFlow ? firstTransaction.destination : defaults?.destination) ?? '');

    // A second weight belongs to the pending first-weight ticket, so its driver
    // takes precedence over older vehicle history. Operators can still edit it.
    const driverSource = isSecondFlow && firstTransaction ? firstTransaction : defaults;
    const nextDriverName = driverSource?.driver_name ?? '';
    const nextDriverPhone = driverSource?.driver_phone ?? '';
    setDriverName(nextDriverName);
    setDriverPhone(nextDriverPhone);
    setDriverDetailsPrefilled(Boolean(nextDriverName || nextDriverPhone));
    setPrefillVehicleKey(activePrefillKey);
  }, [activeVehicleId, firstTransaction, isSecondFlow, prefillVehicleKey, workflowContext]);

  const customerOptions = useMemo(
    () => customerList.map((customer: any) => ({
      value: String(customer.id),
      label: customer.name,
      meta: [customer.phone_number, customer.email].filter(Boolean).join(' · '),
    })),
    [customerList],
  );

  const entryVehicleList = useMemo(() => {
    if (!selectedFirstVehicle || vehicleList.some((vehicle: any) => String(vehicle.id) === String(selectedFirstVehicle.id))) {
      return vehicleList;
    }
    return [selectedFirstVehicle, ...vehicleList];
  }, [selectedFirstVehicle, vehicleList]);

  const vehicleOptions = useMemo(
    () => entryVehicleList.map((vehicle: any) => ({
      value: String(vehicle.id),
      label: vehicle.number_plate,
      meta: [vehicle.customer_name ? `Owner: ${vehicle.customer_name}` : '', vehicle.vehicle_type_name].filter(Boolean).join(' · '),
    })),
    [entryVehicleList],
  );

  const selectedEntryVehicle = entryVehicleList.find((vehicle: any) => String(vehicle.id) === vehicleId);
  const selectedCustomer = customerList.find((customer: any) => String(customer.id) === customerId);
  const isSharedVehicleUse = Boolean(
    allowSharedVehicles
    && selectedEntryVehicle
    && customerId
    && String(selectedEntryVehicle.customer) !== customerId,
  );

  const itemOptions = useMemo(
    () => itemList.map((item: any) => ({
      value: String(item.id),
      label: item.name,
      meta: item.description || undefined,
    })),
    [itemList],
  );

  const createCustomer = async () => {
    const payload = {
      name: customerForm.name.trim(),
      phone_number: customerForm.phone_number.trim(),
      address: customerForm.address.trim(),
      ...(customerForm.email.trim() ? { email: customerForm.email.trim() } : {}),
    };
    const res = await fetch('/api/commercial-weighbridge/customers/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await apiErrorFromResponse(res, 'The customer could not be added.');
    const response = await res.json();
    const customer = response?.data ?? response;
    if (!customer?.id) throw new Error('Customer was created, but no customer record was returned.');
    await queryClient.invalidateQueries({ queryKey: ['wb-customers-entry'] });
    await queryClient.refetchQueries({ queryKey: ['wb-customers-entry'], type: 'active' });
    setCustomerId(String(customer.id));
    const retainSharedVehicle = allowSharedVehicles && Boolean(selectedEntryVehicle);
    if (!retainSharedVehicle) {
      setVehicleId('');
      setVehicleTypeId('');
      setSelectedFirstVehicle(null);
      setItemId('');
      setDestination('');
      setDriverName('');
      setDriverPhone('');
      setDriverDetailsPrefilled(false);
      setPrefillVehicleKey('');
    }
    setCustomerOpen(false);
    setCustomerForm({ name: '', phone_number: '', email: '', address: '' });
    customerErrors.clear();
  };

  const createVehicle = async () => {
    const res = await fetch('/api/commercial-weighbridge/vehicles/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({
        customer: Number(customerId),
        vehicle_type: Number(vehicleForm.vehicle_type || vehicleTypeId),
        number_plate: vehicleForm.number_plate.toUpperCase(),
      }),
    });
    if (!res.ok) throw await apiErrorFromResponse(res, 'The vehicle could not be added.');
    const response = await res.json();
    const vehicle = response?.data ?? response;
    setVehicleId(String(vehicle.id));
    setSelectedFirstVehicle(vehicle);
    if (vehicle.vehicle_type) setVehicleTypeId(String(vehicle.vehicle_type));
    setVehicleOpen(false);
    setVehicleForm({ number_plate: '', vehicle_type: '' });
    vehicleErrors.clear();
    queryClient.invalidateQueries();
  };

  const createItem = async () => {
    if (!effectiveBranchId) throw new Error('Select your branch before adding a commodity.');
    const res = await fetch('/api/commercial-weighbridge/items/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ ...itemForm, branch_id: Number(effectiveBranchId) }),
    });
    if (!res.ok) throw await apiErrorFromResponse(res, 'The commodity could not be added.');
    const response = await res.json();
    const item = response?.data ?? response;
    if (!item?.id) throw new Error('Commodity was created, but no commodity record was returned.');
    queryClient.setQueryData(['wb-items-entry', effectiveBranchId], (current: any) => {
      const rows = Array.isArray(current) ? current : current?.results ?? [];
      if (rows.some((row: any) => String(row.id) === String(item.id))) return current;
      const next = [...rows, item].sort((left, right) => String(left.name).localeCompare(String(right.name)));
      return Array.isArray(current) || !current ? next : { ...current, results: next };
    });
    await queryClient.invalidateQueries({ queryKey: ['wb-items-entry'] });
    setItemId(String(item.id));
    setItemOpen(false);
    setItemForm({ name: '', description: '' });
    itemErrors.clear();
  };

  async function populateVehicleHistoryDefaults(vehicleId: number | string) {
    try {
      const res = await fetch(`/api/commercial-weighbridge/transactions/workflow-context/?vehicle_id=${vehicleId}`, {
        headers: authHeaders(),
      });
      if (!res.ok) return;

      const context = await res.json() as WorkflowContextPayload;
      const defaults = context.latest_transaction_defaults;
      setItemId(defaults?.item_id ? String(defaults.item_id) : '');
      setDestination(defaults?.destination ?? '');
      setDriverName(defaults?.driver_name ?? '');
      setDriverPhone(defaults?.driver_phone ?? '');
      setDriverDetailsPrefilled(Boolean(defaults?.driver_name || defaults?.driver_phone));
      setPrefillVehicleKey(`first:${vehicleId}`);
    } catch {
      // The vehicle remains usable even when it has no prior transaction history.
    }
  }

  function selectRecognizedVehicle(vehicle: any) {
    setPlateInput(String(vehicle.number_plate ?? '').toUpperCase());
    setVehicleForm((current) => ({ ...current, number_plate: String(vehicle.number_plate ?? '').toUpperCase() }));
    setShowVehicleResults(false);
    setPrefillVehicleKey('');
    setDriverName('');
    setDriverPhone('');
    setDriverDetailsPrefilled(false);
    if (isSecondFlow) {
      setItemId('');
      setSelectedVehicle(vehicle);
      setCapturedWeight(null);
      setManualWeight('');
      return;
    }
    // Shared-vehicle mode keeps the selected billing customer. If no customer
    // was selected yet, use the registered owner as the initial choice.
    if (!allowSharedVehicles || !customerId) setCustomerId(String(vehicle.customer));
    setVehicleId(String(vehicle.id));
    setSelectedFirstVehicle(vehicle);
    setVehicleTypeId(vehicle.vehicle_type ? String(vehicle.vehicle_type) : '');
    void populateVehicleHistoryDefaults(vehicle.id);
  }

  function selectBillingCustomer(nextCustomerId: string) {
    const retainSharedVehicle = allowSharedVehicles && Boolean(selectedEntryVehicle);
    setCustomerId(nextCustomerId);
    if (!retainSharedVehicle) {
      setVehicleId('');
      setVehicleTypeId('');
      setSelectedFirstVehicle(null);
      setItemId('');
      setDestination('');
      setDriverName('');
      setDriverPhone('');
      setDriverDetailsPrefilled(false);
      setPrefillVehicleKey('');
      setPlateRecognition(null);
    }
    transactionErrors.clearField('customer');
    transactionErrors.clearField('vehicle');
    transactionErrors.clearField('vehicle_type');
  }

  async function recognizePlate(image: string) {
    setIsRecognizingPlate(true);
    try {
      const res = await fetch('/api/commercial-weighbridge/camera-configs/recognize-plate/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ image, branch_id: effectiveBranchId || undefined }),
      });
      if (!res.ok) throw await apiErrorFromResponse(res, 'The number plate could not be read.');
      const result = await res.json() as PlateRecognition;
      setPlateRecognition(result);
      if (!result.detected) {
        toast({ title: 'Plate not detected', description: result.message, variant: 'destructive' });
        return;
      }

      setPlateInput(result.plate);
      setVehicleForm((current) => ({ ...current, number_plate: result.plate }));
      if (result.vehicle) {
        selectRecognizedVehicle(result.vehicle);
        toast({ title: `Vehicle ${result.plate} found`, description: result.message });
      } else {
        if (isSecondFlow) setSelectedVehicle(null);
        if (!isSecondFlow) {
          setVehicleId('');
          setVehicleTypeId('');
        }
        toast({ title: `Plate ${result.plate} detected`, description: result.message });
      }
    } catch (error) {
      setPlateRecognition(null);
      toast({ title: 'Could not detect number plate', description: formatApiError(error), variant: 'destructive' });
    } finally {
      setIsRecognizingPlate(false);
    }
  }

  async function findVehicleByPlate() {
    const plate = plateInput.trim().toUpperCase();
    if (!plate) {
      toast({ title: 'Enter a number plate', variant: 'destructive' });
      return;
    }
    try {
      const res = await fetch(`/api/commercial-weighbridge/vehicles/?search=${encodeURIComponent(plate)}&page_size=50`, { headers: authHeaders() });
      if (!res.ok) throw await apiErrorFromResponse(res, 'The vehicle lookup failed.');
      const payload = await res.json();
      const results = Array.isArray(payload) ? payload : payload?.results ?? [];
      const normalizedPlate = plate.replace(/[^A-Z0-9]/g, '');
      const vehicle = results.find((candidate: any) => String(candidate.number_plate ?? '').toUpperCase().replace(/[^A-Z0-9]/g, '') === normalizedPlate);
      if (vehicle) {
        selectRecognizedVehicle(vehicle);
        setPlateRecognition({ detected: true, plate: vehicle.number_plate, confidence: 100, matched: true, vehicle, message: 'Registered vehicle found. Review the populated details before continuing.' });
        toast({ title: `Vehicle ${vehicle.number_plate} found` });
        return;
      }
      setPlateRecognition({ detected: true, plate, confidence: 0, matched: false, vehicle: null, message: 'No registered vehicle was found. Correct the plate or add a vehicle.' });
      setVehicleForm((current) => ({ ...current, number_plate: plate }));
      toast({ title: 'Vehicle not registered', description: 'Select a customer, then add this vehicle or correct the plate.', variant: 'destructive' });
    } catch (error) {
      toast({ title: 'Could not find vehicle', description: formatApiError(error), variant: 'destructive' });
    }
  }

  function captureCameraImage(image: string) {
    setCapturedCameraImage(image);
    setPlateRecognition(null);
    void recognizePlate(image);
  }

  function refreshCameraPreviews() {
    setSnapshotVersion((current) => current + 1);
  }

  function handleCapture(weight: number) {
    setCapturedWeight(weight);
    transactionErrors.clearField('gross_weight');
    refreshCameraPreviews();
  }

  function resetSecondFlowState() {
    setPlateInput('');
    setSelectedVehicle(null);
    setShowVehicleResults(false);
    setPlateRecognition(null);
    setDriverName('');
    setDriverPhone('');
    setDriverDetailsPrefilled(false);
    setPrefillVehicleKey('');
  }

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    transactionErrors.clear();
    if (!selectedOperation) {
      transactionErrors.apply({ operation_type: ['Choose the operation type before saving.'] });
      return;
    }
    if (!effectiveWeight || effectiveWeight <= 0) {
      transactionErrors.apply({
        gross_weight: [manualMode
          ? 'Enter a positive weight in kilograms before saving.'
          : 'Capture a stable live weight, or switch to manual mode to enter it.'],
      });
      return;
    }
    if (manualMode && !weightReason.trim()) {
      transactionErrors.apply({ weight_reason: ['Explain why this weight was captured manually before saving.'] });
      return;
    }

    if (isSecondFlow) {
      if (!selectedVehicle || !workflowContext?.has_pending_first_weight || !firstTransaction) {
        transactionErrors.apply({ paired_first_transaction: ['Select a vehicle with an unpaired first weight that is still within the branch age limit.'] });
        return;
      }

      if (!itemId) {
        transactionErrors.apply({ item: ['Select a commodity, or choose EMPTY for an empty vehicle.'] });
        return;
      }

      const payload: Record<string, unknown> = {
        branch: firstTransaction.branch,
        customer: firstTransaction.customer,
        vehicle: selectedVehicle.id,
        vehicle_type: firstTransaction.vehicle_type,
        item: Number(itemId),
        operation_type: selectedOperation.id,
        weight_type: selectedOperation.legacy_weight_type ?? 'Second Weight',
        tare_weight: effectiveWeight,
        net_weight: netWeight ?? 0,
        destination: firstTransaction.destination ?? '',
        operator: operatorName.trim() || (user as any)?.username || '',
        driver_name: driverName.trim(),
        driver_phone: driverPhone.trim(),
        payment_mode: firstTransaction.payment_mode,
        payment_status: firstTransaction.payment_status,
        paired_first_transaction: firstTransaction.id,
        manual_weight_capture: manualMode,
      };
      if (capturedCameraImage) payload.camera_snapshot = capturedCameraImage;
      if (manualMode && weightReason.trim()) payload.weight_reason = weightReason.trim();
      if (manualMode && manualEvidence) {
        payload.manual_evidence_upload = manualEvidence.dataUrl;
        payload.manual_evidence_name = manualEvidence.name;
      }

      create.mutate({ data: payload as any }, {
        onSuccess: (tx: any) => {
          refreshCameraPreviews();
          toast({ title: `Second weight completed - TX-${String(tx?.id ?? '').padStart(5, '0')}` });
          queryClient.invalidateQueries({ queryKey: getListTransactionsQueryKey() });
          setCapturedWeight(null);
          setManualWeight('');
          setWeightReason('');
          setManualEvidence(null);
          setCapturedCameraImage(null);
          resetSecondFlowState();
          setLocation('/weighbridge/transactions');
        },
        onError: transactionErrors.apply,
      });
      return;
    }

    if (!transactionErrors.validateRequired({
      branch: { value: branchId, label: 'Branch' },
      customer: { value: customerId, label: 'Customer' },
      vehicle: { value: vehicleId, label: 'Vehicle' },
      vehicle_type: { value: vehicleTypeId, label: 'Vehicle type' },
      item: { value: itemId, label: 'Commodity' },
      destination: { value: destination, label: 'Destination' },
    })) {
      return;
    }

    const payload: Record<string, unknown> = {
      branch: parseInt(branchId, 10),
      customer: parseInt(customerId, 10),
      vehicle: parseInt(vehicleId, 10),
      operation_type: selectedOperation.id,
      weight_type: selectedOperation.legacy_weight_type ?? 'First Weight',
      gross_weight: effectiveWeight,
      destination: destination.trim(),
      operator: operatorName.trim() || (user as any)?.username || '',
      driver_name: driverName.trim(),
      driver_phone: driverPhone.trim(),
      payment_mode: 'Cash',
      payment_status: 'Pending',
      manual_weight_capture: manualMode,
    };
    if (capturedCameraImage) payload.camera_snapshot = capturedCameraImage;
    if (itemId) payload.item = parseInt(itemId, 10);
    if (vehicleTypeId) payload.vehicle_type = parseInt(vehicleTypeId, 10);
    if (manualMode && weightReason.trim()) payload.weight_reason = weightReason.trim();
    if (manualMode && manualEvidence) {
      payload.manual_evidence_upload = manualEvidence.dataUrl;
      payload.manual_evidence_name = manualEvidence.name;
    }

    create.mutate({ data: payload as any }, {
      onSuccess: (tx: any) => {
        refreshCameraPreviews();
        toast({ title: `First weight logged - TX-${String(tx?.id ?? '').padStart(5, '0')}` });
        queryClient.invalidateQueries({ queryKey: getListTransactionsQueryKey() });
        setCapturedWeight(null);
        setManualWeight('');
        setWeightReason('');
        setManualEvidence(null);
        setCapturedCameraImage(null);
        setLocation('/weighbridge/transactions');
      },
      onError: transactionErrors.apply,
    });
  }

  return (
    <div className="space-y-3">
      <ERPPageHeader
        title={<span className="flex items-center gap-2"><Scale className="h-5 w-5 text-primary" />Weighment Entry</span>}
      />

      <form noValidate onSubmit={handleSubmit} className="grid min-w-0 items-stretch gap-4 xl:min-h-[calc(100vh-19rem)] xl:grid-cols-[minmax(280px,0.68fr)_minmax(0,1.72fr)]">
        <aside className="grid min-w-0 gap-4 xl:grid-rows-2">
          <Card className="flex h-full flex-col overflow-hidden border-primary/20 shadow-sm">
            <CardHeader className="border-b border-primary/15 bg-primary/5 px-4 py-3">
              <CardTitle className={cn('text-sm font-semibold', !effectiveBranchName && 'text-amber-700')}>
                {effectiveBranchName || 'Select branch'}
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-1 flex-col justify-center space-y-3 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-medium text-muted-foreground">
                  {isSecondFlow ? 'Capture tare weight' : 'Capture gross weight'} <span className="text-destructive">*</span>
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setManualMode((current) => !current);
                    setCapturedWeight(null);
                    setManualWeight('');
                    transactionErrors.clearField('gross_weight');
                    transactionErrors.clearField('weight_reason');
                    setManualEvidence(null);
                  }}
                  className={cn(
                    'flex h-8 items-center gap-1.5 rounded-full border px-2.5 py-0 text-[11px] font-bold uppercase tracking-wide',
                    manualMode ? 'border-primary/40 bg-primary/10 text-primary' : 'border-border bg-card text-muted-foreground hover:border-primary/30 hover:text-primary',
                  )}
                >
                  <WifiOff className="h-3 w-3" />
                  {manualMode ? 'Manual mode on' : 'Switch to manual'}
                </button>
              </div>
              {manualMode ? (
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label required>{isSecondFlow ? 'Tare weight (kg)' : 'Gross weight (kg)'}</Label>
                    <Input name="gross_weight" required type="number" min="1" aria-invalid={!!transactionErrors.errors.fields.gross_weight} aria-describedby={transactionErrors.errors.fields.gross_weight ? 'manual-weight-error' : undefined} value={manualWeight} onChange={(event) => { setManualWeight(event.target.value); transactionErrors.clearField('gross_weight'); }} placeholder="Enter weight" />
                    <InlineFormError id="manual-weight-error" messages={transactionErrors.errors.fields.gross_weight} />
                  </div>
                  <div className="space-y-1.5 md:col-span-2">
                    <Label required>Reason</Label>
                    <Textarea name="weight_reason" required rows={2} aria-invalid={!!transactionErrors.errors.fields.weight_reason} aria-describedby={transactionErrors.errors.fields.weight_reason ? 'manual-reason-error' : undefined} value={weightReason} onChange={(event) => { setWeightReason(event.target.value); transactionErrors.clearField('weight_reason'); }} placeholder="Reason for manual capture" />
                    <InlineFormError id="manual-reason-error" messages={transactionErrors.errors.fields.weight_reason} />
                  </div>
                  <div className="space-y-1.5 md:col-span-2">
                    <Label htmlFor="manual-evidence">Evidence attachment <span className="font-normal text-muted-foreground">(optional)</span></Label>
                    <Input
                      id="manual-evidence"
                      type="file"
                      accept="image/jpeg,image/png,application/pdf"
                      onChange={async (event) => {
                        const file = event.target.files?.[0];
                        if (!file) return;
                        try {
                          const dataUrl = await readManualEvidence(file);
                          setManualEvidence({ name: file.name, dataUrl });
                          transactionErrors.clearField('manual_evidence_upload');
                        } catch (error) {
                          setManualEvidence(null);
                          transactionErrors.apply({ manual_evidence_upload: [error instanceof Error ? error.message : 'The evidence file could not be attached.'] });
                        }
                      }}
                    />
                    <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Paperclip className="h-3.5 w-3.5" />{manualEvidence ? `${manualEvidence.name} will be available to the approver.` : 'JPEG, PNG, or PDF up to 8 MB. This will be shown in the workflow review.'}</p>
                    <InlineFormError messages={transactionErrors.errors.fields.manual_evidence_upload} />
                  </div>
                </div>
              ) : (
                <div className="[&_.rounded-xl]:p-3 [&_.mb-3]:mb-2 [&_.mb-4]:mb-2 [&_.text-6xl]:text-5xl [&_.text-5xl]:text-4xl [&_.text-2xl]:text-xl">
                  <LiveIndicator
                    branchId={effectiveBranchId}
                    label={isSecondFlow ? 'Tare Weight' : 'Gross Weight'}
                    capturedWeight={capturedWeight}
                    onCapture={handleCapture}
                    disabled={isSecondFlow ? !workflowContext?.has_pending_first_weight : !branchId}
                  />
                  <InlineFormError messages={transactionErrors.errors.fields.gross_weight} />
                </div>
              )}

              {isSecondFlow && firstTransaction ? (
                <div className="grid gap-3 sm:grid-cols-3">
                  <div className="rounded-lg border px-4 py-3">
                    <div className="text-xs text-muted-foreground">First weight</div>
                    <div className="text-xl font-bold">{Number(firstTransaction.gross_weight ?? 0).toLocaleString()} kg</div>
                  </div>
                  <div className="rounded-lg border px-4 py-3">
                    <div className="text-xs text-muted-foreground">Captured tare</div>
                    <div className="text-xl font-bold">{effectiveWeight != null ? `${effectiveWeight.toLocaleString()} kg` : '—'}</div>
                  </div>
                  <div className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3">
                    <div className="text-xs text-emerald-700">Net weight</div>
                    <div className="text-xl font-bold text-emerald-800">{netWeight != null ? `${netWeight.toLocaleString()} kg` : '—'}</div>
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <CameraPanel
            branchId={effectiveBranchId}
            snapshotVersion={snapshotVersion}
            capturedImage={capturedCameraImage}
            onRefresh={refreshCameraPreviews}
            onCaptureImage={captureCameraImage}
            onClearImage={() => {
              setCapturedCameraImage(null);
              setPlateRecognition(null);
            }}
            onRecognizePlate={recognizePlate}
            isRecognizingPlate={isRecognizingPlate}
            plateRecognition={plateRecognition}
          />
        </aside>

        <section className="flex min-w-0 flex-col gap-4">
          <Card className="flex-1 overflow-hidden border-primary/20 shadow-sm">
            <CardHeader className="border-b border-primary/15 bg-gradient-to-r from-primary/10 via-primary/5 to-transparent py-3">
              <CardTitle className="flex items-center gap-2 text-sm font-bold uppercase tracking-widest">
                <span className="h-2 w-2 rounded-full bg-primary" />
                Vehicle and Transaction Details
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 p-4">
              <FormErrorSummary errors={transactionErrors.errors} title={isSecondFlow ? 'Second weight could not be saved' : 'First weight could not be saved'} />
              <div className="grid gap-3 rounded-xl border border-primary/20 bg-primary/[0.04] p-3 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label required>Operation Type</Label>
                  <Select value={operationTypeId} onValueChange={(value) => { setOperationTypeId(value); transactionErrors.clearField('operation_type'); }}>
                    <SelectTrigger name="operation_type" aria-required="true" aria-invalid={!!transactionErrors.errors.fields.operation_type} aria-describedby={transactionErrors.errors.fields.operation_type ? 'operation-type-error' : undefined}>
                      <SelectValue placeholder="Select operation type" />
                    </SelectTrigger>
                    <SelectContent>
                      {operationTypeList.map((row) => (
                        <SelectItem key={row.id} value={String(row.id)}>
                          {row.name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <InlineFormError id="operation-type-error" messages={transactionErrors.errors.fields.operation_type} />
                </div>
                {shouldShowBranchSelector ? (
                  <div className="space-y-1.5">
                    <Label required>Branch</Label>
                    <Select value={effectiveBranchId} onValueChange={(value) => { setBranchId(value); transactionErrors.clearField('branch'); }} disabled={isSecondFlow && !!firstTransaction}>
                      <SelectTrigger name="branch" aria-required="true" aria-invalid={!!transactionErrors.errors.fields.branch} aria-describedby={transactionErrors.errors.fields.branch ? 'branch-error' : undefined}><SelectValue placeholder="Select branch" /></SelectTrigger>
                      <SelectContent>
                        {selectableBranchList.map((branch: any) => (
                          <SelectItem key={branch.id} value={String(branch.id)}>{branch.name}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <InlineFormError id="branch-error" messages={transactionErrors.errors.fields.branch} />
                  </div>
                ) : (
                  <div className="flex items-center rounded-lg border border-dashed border-primary/25 bg-background/70 px-3 text-xs text-muted-foreground">
                    <span><span className="font-bold text-destructive">*</span> Required fields</span>
                  </div>
                )}
              </div>

              {isSecondFlow ? (
                <>
                  <div className="relative">
                    <Label required className="mb-1.5 block">Vehicle plate</Label>
                    <div className="flex items-center gap-2 rounded-lg border px-3 py-2 focus-within:ring-2 focus-within:ring-primary">
                      <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <input
                        name="paired_first_transaction"
                        aria-invalid={!!transactionErrors.errors.fields.paired_first_transaction}
                        aria-describedby={transactionErrors.errors.fields.paired_first_transaction ? 'paired-first-error' : undefined}
                        className="flex-1 bg-transparent font-mono text-lg font-bold uppercase tracking-widest outline-none placeholder:font-normal placeholder:tracking-normal"
                        value={plateInput}
                        onChange={(event) => {
                          setPlateInput(event.target.value.toUpperCase());
                          setShowVehicleResults(true);
                          setSelectedVehicle(null);
                          setItemId('');
                          setPlateRecognition(null);
                          setDriverName('');
                          setDriverPhone('');
                          setDriverDetailsPrefilled(false);
                          setPrefillVehicleKey('');
                          transactionErrors.clearField('paired_first_transaction');
                        }}
                        onFocus={() => setShowVehicleResults(true)}
                      />
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="shrink-0"
                        onClick={() => void findVehicleByPlate()}
                        disabled={!plateInput.trim()}
                      >
                        <Search className="mr-1.5 h-4 w-4" />Find vehicle
                      </Button>
                      {searchingVehicles ? <span className="text-xs text-muted-foreground">searching…</span> : null}
                    </div>
                    {showVehicleResults && plateInput.trim().length >= 2 && (
                      <div className="absolute left-0 right-0 top-full z-20 mt-1 max-h-56 overflow-y-auto rounded-lg border bg-card shadow-lg">
                        {searchedVehicles.length === 0 ? (
                          <div className="p-4 text-sm text-muted-foreground">No vehicles found for "{plateInput}"</div>
                        ) : searchedVehicles.map((vehicle: any) => (
                          <button
                            key={vehicle.id}
                            type="button"
                            className="flex w-full items-center justify-between border-b px-4 py-3 text-left transition-colors hover:bg-muted/60 last:border-b-0"
                            onClick={() => {
                              selectRecognizedVehicle(vehicle);
                              setPlateRecognition(null);
                            }}
                          >
                            <span className="font-mono font-bold uppercase tracking-wide">{vehicle.number_plate}</span>
                            <span className="text-xs text-muted-foreground">
                              {vehicle.customer_name}{vehicle.vehicle_type_name ? ` · ${vehicle.vehicle_type_name}` : ''}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  <InlineFormError id="paired-first-error" messages={transactionErrors.errors.fields.paired_first_transaction} />

                  {selectedVehicle ? (
                    <div className={cn(
                      'rounded-xl border p-4',
                      workflowContext?.has_pending_first_weight
                        ? 'border-emerald-300 bg-emerald-50/70'
                        : 'border-orange-300 bg-orange-50/70',
                    )}>
                      {loadingWorkflow ? (
                        <div className="text-sm text-muted-foreground">Checking pending first weight…</div>
                      ) : workflowContext?.has_pending_first_weight ? (
                        <div className="space-y-2">
                          <div className="font-semibold text-emerald-800">Pending first weight found</div>
                          <div className="grid gap-2 text-sm sm:grid-cols-2">
                            <div>Ticket: <span className="font-mono font-bold">TX-{String(firstTransaction?.id).padStart(5, '0')}</span></div>
                            <div>Gross: <span className="font-mono font-bold">{Number(firstTransaction?.gross_weight ?? 0).toLocaleString()} kg</span></div>
                            <div>Customer: <span className="font-semibold">{workflowContext?.customer_name}</span></div>
                            <div>Branch: <span className="font-semibold">{firstTransaction?.branch_name}</span></div>
                            {firstTransaction?.item_name ? <div>Item: <span className="font-semibold">{firstTransaction.item_name}</span></div> : null}
                            {firstTransaction?.destination ? <div>Destination: <span className="font-semibold">{firstTransaction.destination}</span></div> : null}
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-1">
                          <div className="font-semibold text-orange-800">No pending first weight</div>
                          <div className="text-sm text-orange-700">{workflowContext?.message ?? 'A matching first weight was not found.'}</div>
                        </div>
                      )}
                    </div>
                  ) : null}
                  {duplicateOpenSecondWeight ? (
                    <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                      Open second-flow draft found for this vehicle: <span className="font-mono font-bold">TX-{String(duplicateOpenSecondWeight.id).padStart(5, '0')}</span>. Complete that record before capturing another one.
                    </div>
                  ) : null}
                </>
              ) : (
                <div className="space-y-3">
                  <section className="rounded-xl border border-primary/15 bg-card p-3 shadow-sm">
                    <div className="mb-3 flex items-center gap-3">
                      <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-sm font-bold text-primary-foreground">1</span>
                      <div>
                        <h3 className="flex items-center gap-2 font-semibold"><Truck className="h-4 w-4 text-primary" />Vehicle account</h3>
                        <p className="text-xs text-muted-foreground">Choose the customer and registered vehicle for this ticket.</p>
                      </div>
                    </div>
                    <div className="mb-3 grid gap-1.5">
                      <Label htmlFor="vehicle-plate-lookup">Vehicle plate</Label>
                      <div className="flex gap-2">
                        <Input
                          id="vehicle-plate-lookup"
                          className="font-mono font-bold uppercase tracking-wider"
                          value={plateInput}
                          onChange={(event) => {
                            const plate = event.target.value.toUpperCase();
                            setPlateInput(plate);
                            setVehicleForm((current) => ({ ...current, number_plate: plate }));
                            setVehicleId('');
                            setVehicleTypeId('');
                            setSelectedFirstVehicle(null);
                            setPlateRecognition(null);
                            transactionErrors.clearField('vehicle');
                            transactionErrors.clearField('vehicle_type');
                          }}
                          placeholder="Enter vehicle plate"
                        />
                        <Button type="button" variant="outline" className="shrink-0" onClick={() => void findVehicleByPlate()}>
                          <Search className="mr-1.5 h-4 w-4" />Find vehicle
                        </Button>
                      </div>
                      {plateRecognition ? (
                        <p className={cn('text-xs', plateRecognition.matched ? 'text-emerald-700' : 'text-amber-700')}>{plateRecognition.message}</p>
                      ) : null}
                    </div>
                    <div className="grid gap-3 md:grid-cols-2">
                      <div className="space-y-1.5">
                        <div className="flex min-h-8 items-center justify-between gap-3">
                          <Label required>Customer</Label>
                          {canAddCustomer ? <Button type="button" variant="outline" size="sm" className="h-8 gap-1 border-primary/25 text-primary hover:bg-primary/10 hover:text-primary" onClick={() => setCustomerOpen(true)}><Plus className="h-3.5 w-3.5" /> Add Customer</Button> : null}
                        </div>
                        <SearchSelect value={customerId} onChange={selectBillingCustomer} placeholder="Search customer" searchPlaceholder="Search customer" emptyLabel="No customers found" options={customerOptions} />
                        <InlineFormError messages={transactionErrors.errors.fields.customer} />
                      </div>
                      <div className="space-y-1.5">
                        <div className="flex min-h-8 items-center justify-between gap-3">
                          <Label required>Vehicle</Label>
                          {canAddVehicle ? <Button type="button" variant="outline" size="sm" className="h-8 gap-1 border-primary/25 text-primary hover:bg-primary/10 hover:text-primary" onClick={() => { setVehicleForm((current) => ({ ...current, number_plate: plateInput.trim().toUpperCase() })); setVehicleOpen(true); }} disabled={!customerId}><Plus className="h-3.5 w-3.5" /> Add Vehicle</Button> : null}
                        </div>
                        <SearchSelect value={vehicleId} onChange={(value) => { setPrefillVehicleKey(''); setDriverName(''); setDriverPhone(''); setDriverDetailsPrefilled(false); setVehicleId(value); const selected = entryVehicleList.find((vehicle: any) => String(vehicle.id) === value); setSelectedFirstVehicle(selected ?? null); setVehicleTypeId(selected?.vehicle_type ? String(selected.vehicle_type) : ''); setPlateInput(selected?.number_plate ?? ''); setPlateRecognition(null); transactionErrors.clearField('vehicle'); transactionErrors.clearField('vehicle_type'); }} placeholder={customerId || allowSharedVehicles ? 'Search vehicle' : 'Select customer first'} searchPlaceholder="Search vehicle" emptyLabel="No vehicles found" disabled={!customerId && !allowSharedVehicles} options={vehicleOptions} />
                        <InlineFormError messages={transactionErrors.errors.fields.vehicle} />
                        <InlineFormError messages={transactionErrors.errors.fields.vehicle_type} />
                      </div>
                      {isSharedVehicleUse ? (
                        <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 md:col-span-2">
                          Shared vehicle: <strong>{selectedEntryVehicle?.number_plate}</strong> is registered to <strong>{selectedEntryVehicle?.customer_name}</strong>, but this weighment will be billed to <strong>{selectedCustomer?.name}</strong>.
                        </div>
                      ) : null}
                      {duplicateOpenFirstWeight ? <div role="status" className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 md:col-span-2"><p>{duplicateOpenFirstWeight.message || `TX-${String(duplicateOpenFirstWeight.id).padStart(5, '0')} is still open. Complete approval and any required payment before saving another first weight.`}</p><Link className="mt-2 inline-block font-semibold underline" href={`/transactions/${duplicateOpenFirstWeight.id}`}>Open ticket and payment details</Link></div> : null}
                    </div>
                  </section>
                  <div className="grid gap-3 xl:grid-cols-2">
                    <section className="rounded-xl border border-primary/15 bg-card p-3 shadow-sm">
                      <div className="mb-3 flex items-center gap-3"><span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-sm font-bold text-primary-foreground">2</span><div><h3 className="flex items-center gap-2 font-semibold"><Package className="h-4 w-4 text-primary" />Load details</h3><p className="text-xs text-muted-foreground">Record what the vehicle is carrying and where it is going.</p></div></div>
                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="space-y-1.5"><div className="flex min-h-8 items-center justify-between gap-3"><Label required>Commodity</Label>{canAddItem ? <Button type="button" variant="outline" size="sm" className="h-8 gap-1 border-primary/25 text-primary hover:bg-primary/10 hover:text-primary" onClick={() => setItemOpen(true)}><Plus className="h-3.5 w-3.5" /> Add Item</Button> : null}</div><SearchSelect value={itemId} onChange={(value) => { setItemId(value); transactionErrors.clearField('item'); }} placeholder="Search commodity" searchPlaceholder="Search commodities..." emptyLabel="No commodities found." options={itemOptions} /><InlineFormError id="item-error" messages={transactionErrors.errors.fields.item} /></div>
                        <div className="space-y-1.5"><div className="flex min-h-8 items-center"><Label required>Destination</Label></div><Input name="destination" required aria-invalid={!!transactionErrors.errors.fields.destination} aria-describedby={transactionErrors.errors.fields.destination ? 'destination-error' : undefined} value={destination} onChange={(event) => { setDestination(event.target.value); transactionErrors.clearField('destination'); }} placeholder="Enter destination" /><InlineFormError id="destination-error" messages={transactionErrors.errors.fields.destination} /></div>
                      </div>
                    </section>
                    <section className="rounded-xl border border-primary/15 bg-card p-3 shadow-sm">
                      <div className="mb-3 flex items-center gap-3"><span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-sm font-bold text-primary-foreground">3</span><div><h3 className="flex items-center gap-2 font-semibold"><UserRound className="h-4 w-4 text-primary" />Driver details</h3><p className="text-xs text-muted-foreground">{driverDetailsPrefilled ? 'Loaded from this vehicle’s latest ticket. You can edit the details.' : 'Optional contact details for ticket follow-up.'}</p></div></div>
                      <div className="grid gap-3 sm:grid-cols-2"><div className="space-y-1.5"><div className="flex min-h-8 items-center"><Label>Driver Name</Label></div><Input value={driverName} onChange={(event) => { setDriverName(event.target.value); setDriverDetailsPrefilled(false); }} placeholder="Driver name" /></div><div className="space-y-1.5"><div className="flex min-h-8 items-center"><Label>Driver Phone</Label></div><Input type="tel" value={driverPhone} onChange={(event) => { setDriverPhone(event.target.value); setDriverDetailsPrefilled(false); }} placeholder="Driver phone" /></div></div>
                    </section>
                  </div>
                </div>
              )}

              {isSecondFlow && firstTransaction ? (
                <section className="rounded-xl border border-primary/15 bg-card p-3 shadow-sm">
                  <div className="mb-3">
                    <h3 className="flex items-center gap-2 font-semibold"><Package className="h-4 w-4 text-primary" />Return load and driver</h3>
                    <p className="text-xs text-muted-foreground">Loaded from the first-weight ticket. Update the commodity and driver for this visit. Choose EMPTY if the vehicle has no load.</p>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-1.5 sm:col-span-2">
                      <div className="flex min-h-8 items-center justify-between gap-3">
                        <Label required>Item / Commodity</Label>
                        {canAddItem ? <Button type="button" variant="outline" size="sm" className="h-8 gap-1" onClick={() => setItemOpen(true)}><Plus className="h-3.5 w-3.5" /> Add Item</Button> : null}
                      </div>
                      <SearchSelect
                        value={itemId}
                        onChange={(value) => { setItemId(value); transactionErrors.clearField('item'); }}
                        placeholder="Search commodity"
                        searchPlaceholder="Search commodities..."
                        emptyLabel="No commodities found."
                        options={itemOptions}
                      />
                      <InlineFormError id="second-item-error" messages={transactionErrors.errors.fields.item} />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="second-driver-name">Driver Name</Label>
                      <Input id="second-driver-name" value={driverName} onChange={(event) => { setDriverName(event.target.value); setDriverDetailsPrefilled(false); }} placeholder="Driver name" />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="second-driver-phone">Driver Phone</Label>
                      <Input id="second-driver-phone" type="tel" value={driverPhone} onChange={(event) => { setDriverPhone(event.target.value); setDriverDetailsPrefilled(false); }} placeholder="Driver phone" />
                    </div>
                  </div>
                </section>
              ) : null}
            </CardContent>
          </Card>

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/20 bg-background/95 p-3 shadow-lg">
            <p className="hidden text-sm text-muted-foreground sm:block">Review the vehicle and captured weight before saving.</p>
            <div className="ml-auto flex flex-wrap items-center justify-end gap-3">
              <Button type="button" variant="outline" onClick={() => setLocation('/weighbridge/transactions')}>
                Close
              </Button>
              <Button type="submit" className="h-11 min-w-48 bg-primary px-6 text-primary-foreground shadow-sm hover:bg-primary/90" disabled={create.isPending || hasDuplicateOpenTransaction}>
                {create.isPending
                  ? 'Saving…'
                  : isSecondFlow
                    ? 'Complete Second Weight'
                    : 'Submit First Weight'}
              </Button>
            </div>
          </div>
        </section>
      </form>

      <Dialog open={customerOpen} onOpenChange={(open) => { setCustomerOpen(open); if (!open) customerErrors.clear(); }}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Add Customer</DialogTitle></DialogHeader>
          <form className="grid gap-3" noValidate onSubmit={(event) => {
            event.preventDefault();
            if (!customerErrors.validateRequired({
              name: { value: customerForm.name, label: 'Customer name' },
              phone_number: { value: customerForm.phone_number, label: 'Phone number' },
            })) return;
            createCustomer().catch(customerErrors.apply);
          }}>
            <FormErrorSummary errors={customerErrors.errors} title="Customer could not be saved" />
            <div className="space-y-1.5">
              <Label required htmlFor="new-customer-name">Customer name</Label>
              <Input id="new-customer-name" name="name" required autoFocus aria-invalid={!!customerErrors.errors.fields.name} aria-describedby={customerErrors.errors.fields.name ? 'new-customer-name-error' : undefined} placeholder="Enter customer name" value={customerForm.name} onChange={(event) => { setCustomerForm((current) => ({ ...current, name: event.target.value })); customerErrors.clearField('name'); }} />
              <InlineFormError id="new-customer-name-error" messages={customerErrors.errors.fields.name} />
            </div>
            <div className="space-y-1.5">
              <Label required htmlFor="new-customer-phone">Phone number</Label>
              <Input id="new-customer-phone" name="phone_number" required type="tel" aria-invalid={!!customerErrors.errors.fields.phone_number} aria-describedby={customerErrors.errors.fields.phone_number ? 'new-customer-phone-error' : undefined} placeholder="Enter phone number" value={customerForm.phone_number} onChange={(event) => { setCustomerForm((current) => ({ ...current, phone_number: event.target.value })); customerErrors.clearField('phone_number'); }} />
              <InlineFormError id="new-customer-phone-error" messages={customerErrors.errors.fields.phone_number} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-customer-email">Email address</Label>
              <Input id="new-customer-email" name="email" type="email" aria-invalid={!!customerErrors.errors.fields.email} aria-describedby={customerErrors.errors.fields.email ? 'new-customer-email-error' : undefined} placeholder="Optional email address" value={customerForm.email} onChange={(event) => { setCustomerForm((current) => ({ ...current, email: event.target.value })); customerErrors.clearField('email'); }} />
              <InlineFormError id="new-customer-email-error" messages={customerErrors.errors.fields.email} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-customer-address">Address</Label>
              <Textarea id="new-customer-address" name="address" aria-invalid={!!customerErrors.errors.fields.address} aria-describedby={customerErrors.errors.fields.address ? 'new-customer-address-error' : undefined} placeholder="Optional address" value={customerForm.address} onChange={(event) => { setCustomerForm((current) => ({ ...current, address: event.target.value })); customerErrors.clearField('address'); }} rows={2} />
              <InlineFormError id="new-customer-address-error" messages={customerErrors.errors.fields.address} />
            </div>
            <p className="text-xs text-muted-foreground"><span className="font-bold text-destructive">*</span> Required fields</p>
            <Button type="submit">
              Save Customer
            </Button>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={vehicleOpen} onOpenChange={(open) => { setVehicleOpen(open); if (!open) vehicleErrors.clear(); }}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Add Vehicle</DialogTitle></DialogHeader>
          <form className="grid gap-3" noValidate onSubmit={(event) => {
            event.preventDefault();
            if (!vehicleErrors.validateRequired({
              number_plate: { value: vehicleForm.number_plate, label: 'Number plate' },
              vehicle_type: { value: vehicleForm.vehicle_type || vehicleTypeId, label: 'Vehicle type' },
            })) return;
            createVehicle().catch(vehicleErrors.apply);
          }}>
            <FormErrorSummary errors={vehicleErrors.errors} title="Vehicle could not be saved" />
            <InlineFormError messages={vehicleErrors.errors.fields.customer} />
            <div className="space-y-1.5">
              <Label required htmlFor="new-vehicle-plate">Number plate</Label>
              <Input id="new-vehicle-plate" name="number_plate" required autoFocus aria-invalid={!!vehicleErrors.errors.fields.number_plate} aria-describedby={vehicleErrors.errors.fields.number_plate ? 'new-vehicle-plate-error' : undefined} placeholder="Enter number plate" value={vehicleForm.number_plate} onChange={(event) => { setVehicleForm((current) => ({ ...current, number_plate: event.target.value.toUpperCase() })); vehicleErrors.clearField('number_plate'); }} />
              <InlineFormError id="new-vehicle-plate-error" messages={vehicleErrors.errors.fields.number_plate} />
            </div>
            <div className="space-y-1.5">
              <Label required>Vehicle type</Label>
            <Select value={vehicleForm.vehicle_type || vehicleTypeId} onValueChange={(value) => { setVehicleForm((current) => ({ ...current, vehicle_type: value })); vehicleErrors.clearField('vehicle_type'); }}>
              <SelectTrigger name="vehicle_type" aria-required="true" aria-invalid={!!vehicleErrors.errors.fields.vehicle_type} aria-describedby={vehicleErrors.errors.fields.vehicle_type ? 'new-vehicle-type-error' : undefined}><SelectValue placeholder="Select vehicle type…" /></SelectTrigger>
              <SelectContent>
                {vehicleTypeList.map((vehicleType: any) => (
                  <SelectItem key={vehicleType.id} value={String(vehicleType.id)}>{vehicleType.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
              <InlineFormError id="new-vehicle-type-error" messages={vehicleErrors.errors.fields.vehicle_type} />
            </div>
            <Button type="submit" disabled={!customerId || !(vehicleForm.vehicle_type || vehicleTypeId)}>
              Save Vehicle
            </Button>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={itemOpen} onOpenChange={(open) => { setItemOpen(open); if (!open) itemErrors.clear(); }}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Add Item</DialogTitle></DialogHeader>
          <form className="grid gap-3" noValidate onSubmit={(event) => {
            event.preventDefault();
            if (!itemErrors.validateRequired({ name: { value: itemForm.name, label: 'Commodity name' } })) return;
            createItem().catch(itemErrors.apply);
          }}>
            <FormErrorSummary errors={itemErrors.errors} title="Commodity could not be saved" />
            <div className="space-y-1.5">
              <Label required htmlFor="new-item-name">Commodity name</Label>
              <Input id="new-item-name" name="name" required autoFocus aria-invalid={!!itemErrors.errors.fields.name} aria-describedby={itemErrors.errors.fields.name ? 'new-item-name-error' : undefined} placeholder="Enter commodity name" value={itemForm.name} onChange={(event) => { setItemForm((current) => ({ ...current, name: event.target.value })); itemErrors.clearField('name'); }} />
              <InlineFormError id="new-item-name-error" messages={itemErrors.errors.fields.name} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-item-description">Description</Label>
              <Textarea id="new-item-description" name="description" aria-invalid={!!itemErrors.errors.fields.description} aria-describedby={itemErrors.errors.fields.description ? 'new-item-description-error' : undefined} placeholder="Optional description" value={itemForm.description} onChange={(event) => { setItemForm((current) => ({ ...current, description: event.target.value })); itemErrors.clearField('description'); }} rows={2} />
              <InlineFormError id="new-item-description-error" messages={itemErrors.errors.fields.description} />
            </div>
            <Button type="submit">
              Save Item
            </Button>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
