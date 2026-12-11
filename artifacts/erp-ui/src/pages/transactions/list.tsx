import { readPaymentResponse } from "@/lib/payment-response";
import { ERPPageTitle } from "@/components/erp/workspace/page-title";
import { ListingPagination as Pagination } from '@/components/erp/listing/pagination';
import { ERPFilterBar } from "@/components/erp/listing/filter-bar";
import { ERPListingScope, ERPListingActions, ERPToolbarDock } from '@/components/erp/listing/listing-scope';
/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { useState, useCallback, useMemo, useRef, useEffect } from 'react';
import { Link } from 'wouter';
import { useAuth } from '@/context/use-auth';
import { ERP_BRANCHES_QUERY_KEY, fetchErpBranches } from '@/lib/branches';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  Plus, Search, Scale, ChevronLeft, ChevronRight,
  ChevronsLeft, ChevronsRight, Printer, SlidersHorizontal, CalendarRange, X,
  GripVertical, Download,
} from 'lucide-react';
import { CAN_APPROVE, CAN_RECALL, CAN_EXPORT, CAN_RECEIVE_PAYMENT } from '@/lib/roles';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { useToast } from '@/hooks/use-toast';
import { Badge } from '@/components/ui/badge';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Popover, PopoverContent, PopoverTrigger,
} from '@/components/ui/popover';
import { ReceiptDialog, type ReceiptTransaction } from '@/components/weighbridge/receipt';
import { apiErrorFromResponse, formatApiError } from '@/lib/api-errors';

// ── Types & constants ─────────────────────────────────────────────────────────

const STATUS_COLORS: Record<string, string> = {
  Draft:     'bg-slate-100 text-slate-800 border-slate-200 dark:bg-slate-900/30 dark:text-slate-300',
  'In Progress': 'bg-blue-100 text-blue-800 border-blue-200 dark:bg-blue-900/30 dark:text-blue-300',
  Recalled:  'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-900/30 dark:text-amber-400',
  Rejected:  'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-900/30 dark:text-rose-400',
  Completed: 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-400',
  Paid:      'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-900/30 dark:text-emerald-400',
};

function transactionOperatorName(t: any) {
  return t.actor_display_name || t.actor_username || t.operator || '—';
}

interface ColDef {
  key: string;
  label: string;
  render: (t: any) => React.ReactNode;
  width?: string;
  align?: 'left' | 'right' | 'center';
}

const ALL_COLUMNS: ColDef[] = [
  {
    key: 'id', label: 'TxID',
    render: t => (
      <Link href={`/weighbridge/transactions/${t.id}`}
        className="text-primary hover:underline font-mono font-bold text-xs">
        {String(t.id).padStart(5, '0')}
      </Link>
    ),
    width: '70px',
  },
  { key: 'vehicle_plate',     label: 'Vehicle',       render: t => <span className="font-mono font-bold text-xs">{t.vehicle_plate}</span> },
  { key: 'customer_name',     label: 'Customer',      render: t => <span className="font-medium text-sm">{t.customer_name}</span> },
  { key: 'branch_name',       label: 'Branch',        render: t => <span className="text-xs text-muted-foreground">{t.branch_name ?? '—'}</span> },
  { key: 'item_name',         label: 'Item',          render: t => <span className="text-xs uppercase tracking-wide text-muted-foreground">{t.item_name || '—'}</span> },
  { key: 'vehicle_type_name', label: 'Vehicle Type',     render: t => <span className="text-xs text-muted-foreground">{t.vehicle_type_name || '—'}</span> },
  {
    key: 'weight_type', label: 'Type',
    render: t => (
      <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold tracking-widest uppercase border ${
        t.weight_type === 'First Weight'
          ? 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/30 dark:text-blue-400'
          : 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-900/30 dark:text-violet-400'
      }`}>
        {t.weight_type === 'First Weight' ? '1ST' : t.weight_type === 'Second Weight' ? '2ND' : t.weight_type}
      </span>
    ),
    align: 'center', width: '60px',
  },
  { key: 'gross_weight', label: 'Gross (kg)', render: t => <span className="font-mono text-xs text-right block">{t.gross_weight ? Number(t.gross_weight).toLocaleString() : '—'}</span>, align: 'right' },
  { key: 'tare_weight',  label: 'Tare (kg)',  render: t => <span className="font-mono text-xs text-right block">{t.tare_weight  ? Number(t.tare_weight).toLocaleString()  : '—'}</span>, align: 'right' },
  { key: 'net_weight',   label: 'Net (kg)',   render: t => <span className={`font-mono font-bold text-xs text-right block ${t.net_weight ? 'text-emerald-600 dark:text-emerald-400' : 'text-muted-foreground'}`}>{t.net_weight ? Number(t.net_weight).toLocaleString() : '—'}</span>, align: 'right' },
  { key: 'charge',       label: 'Charge',     render: t => <span className="font-mono text-xs text-right block">{t.charge ? `KES ${Number(t.charge).toLocaleString()}` : '—'}</span>, align: 'right' },
  { key: 'destination',  label: 'Destination', render: t => <span className="text-xs text-muted-foreground">{t.destination || '—'}</span> },
  { key: 'payment_mode', label: 'Pay. Mode',  render: t => <span className="text-xs">{t.payment_mode || '—'}</span> },
  {
    key: 'status', label: 'Status',
    render: t => (
      <span className={`px-2 py-0.5 rounded text-[10px] font-bold tracking-widest uppercase border ${STATUS_COLORS[t.status] ?? 'bg-secondary border-border'}`}>
        {t.status}
      </span>
    ),
    align: 'center',
  },
  {
    key: 'payment_status', label: 'Payment',
    render: t => (
      <div className="space-y-1 text-left">
        <span className={`inline-flex px-2 py-0.5 rounded text-[10px] font-bold tracking-widest uppercase border ${STATUS_COLORS[t.payment_status] ?? 'bg-orange-100 text-orange-800 border-orange-200'}`}>
          {t.payment_status || 'Pending'}
        </span>
        {(t.payment_reference || t.payment_received_at) ? (
          <div className="text-[10px] text-muted-foreground">
            {t.payment_reference ? <span className="font-mono">{t.payment_reference}</span> : null}
            {t.payment_reference && t.payment_received_at ? ' · ' : null}
            {t.payment_received_at ? new Date(t.payment_received_at).toLocaleString('en-KE', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : null}
          </div>
        ) : null}
      </div>
    ),
    align: 'center',
  },
  { key: 'operator', label: 'Operator', render: t => <span className="text-xs text-muted-foreground">{transactionOperatorName(t)}</span> },
  { key: 'driver_name', label: 'Driver', render: t => <span className="text-xs text-muted-foreground">{t.driver_name || '—'}</span> },
  { key: 'driver_phone', label: 'Driver Phone', render: t => <span className="font-mono text-xs text-muted-foreground whitespace-nowrap">{t.driver_phone || '—'}</span> },
  { key: 'gross_weight_date', label: 'First Wt. Date', render: t => <span className="text-xs font-mono text-muted-foreground whitespace-nowrap">{t.gross_weight_date ? new Date(t.gross_weight_date).toLocaleString('en-KE', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '—'}</span> },
  { key: 'tare_weight_date',  label: 'Second Wt. Date', render: t => <span className="text-xs font-mono text-muted-foreground whitespace-nowrap">{t.tare_weight_date  ? new Date(t.tare_weight_date).toLocaleString('en-KE',  { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '—'}</span> },
  { key: 'created_at', label: 'Created', render: t => <span className="text-xs font-mono text-muted-foreground whitespace-nowrap">{t.created_at ? new Date(t.created_at).toLocaleString('en-KE', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '—'}</span> },
  { key: 'updated_at', label: 'Updated', render: t => <span className="text-xs font-mono text-muted-foreground whitespace-nowrap">{t.updated_at ? new Date(t.updated_at).toLocaleString('en-KE', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '—'}</span> },
];

const DEFAULT_COL_KEYS = ['id','vehicle_plate','vehicle_type_name','customer_name','item_name','weight_type','net_weight','charge','status','payment_status'];
const STORAGE_COL_KEY = 'sl-erp-tx-columns-v2';
const BULK_ACTIONS = [
  { value: 'approve', label: 'Approve Selected' },
  { value: 'recall', label: 'Recall Selected' },
  { value: 'receive_payment', label: 'Receive Payment' },
] as const;

type BulkAction = (typeof BULK_ACTIONS)[number]['value'];

function canApproveTransaction(t: any) {
  const unpaidFirst = t.weight_type === 'First Weight' && t.payment_required !== false && t.payment_status !== 'Paid' && String(t.payment_mode).toLowerCase() !== 'debt';
  return ['Draft', 'Recalled'].includes(t.status) && !t.approval_status && !!t.manual_weight_capture && !unpaidFirst;
}

function canRecallTransaction(t: any) {
  return t.status === 'Completed';
}

function canReceivePaymentTransaction(t: any) {
  return t.payment_required !== false && t.payment_status !== 'Paid' && t.status !== 'Rejected';
}

function loadColumns(): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_COL_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    if (Array.isArray(parsed) && parsed.length > 0) return parsed;
    const previous = JSON.parse(localStorage.getItem('sl-erp-tx-columns') || 'null');
    if (Array.isArray(previous) && previous.length > 0) {
      const keys = previous.filter(key => ALL_COLUMNS.some(column => column.key === key));
      if (!keys.includes('vehicle_type_name')) keys.splice(Math.max(0, keys.indexOf('vehicle_plate') + 1), 0, 'vehicle_type_name');
      saveColumns(keys);
      return keys;
    }
  } catch {}
  return DEFAULT_COL_KEYS;
}

function saveColumns(keys: string[]) {
  try { localStorage.setItem(STORAGE_COL_KEY, JSON.stringify(keys)); } catch {}
}

// ── Column picker popover ─────────────────────────────────────────────────────

function ColumnPicker({ visibleKeys, onChange }: { visibleKeys: string[]; onChange: (keys: string[]) => void }) {
  const dragIndex = useRef<number | null>(null);

  const toggle = (key: string) => {
    if (visibleKeys.includes(key)) {
      if (visibleKeys.length <= 2) return; // always keep at least 2
      onChange(visibleKeys.filter(k => k !== key));
    } else {
      onChange([...visibleKeys, key]);
    }
  };

  const handleDragStart = (i: number) => { dragIndex.current = i; };
  const handleDragOver  = (e: React.DragEvent, i: number) => {
    e.preventDefault();
    if (dragIndex.current === null || dragIndex.current === i) return;
    const next = [...visibleKeys];
    const [moved] = next.splice(dragIndex.current, 1);
    next.splice(i, 0, moved);
    dragIndex.current = i;
    onChange(next);
  };

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" className="gap-2 text-xs font-medium h-8">
          <SlidersHorizontal className="h-3.5 w-3.5" />
          Columns
          <Badge variant="secondary" className="text-[10px] px-1.5 py-0 font-bold">{visibleKeys.length}</Badge>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-64 p-3" align="end">
        <div className="text-xs font-bold uppercase tracking-widest text-muted-foreground mb-2">
          Columns — drag to reorder
        </div>
        {/* Visible columns (draggable) */}
        <div className="space-y-0.5 mb-3">
          {visibleKeys.map((key, i) => {
            const col = ALL_COLUMNS.find(c => c.key === key);
            if (!col) return null;
            return (
              <div
                key={key}
                draggable
                onDragStart={() => handleDragStart(i)}
                onDragOver={e => handleDragOver(e, i)}
                className="flex items-center gap-2 px-2 py-1.5 rounded bg-muted/40 cursor-grab active:cursor-grabbing hover:bg-muted/60 transition-colors"
              >
                <GripVertical className="h-3 w-3 text-muted-foreground/50 shrink-0" />
                <span className="flex-1 text-xs font-medium">{col.label}</span>
                <button
                  onClick={() => toggle(key)}
                  className="h-4 w-4 flex items-center justify-center rounded-sm text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            );
          })}
        </div>
        {/* Hidden columns */}
        <div className="text-xs font-bold uppercase tracking-widest text-muted-foreground/60 mb-1.5">Add columns</div>
        <div className="space-y-0.5 max-h-48 overflow-y-auto">
          {ALL_COLUMNS.filter(c => !visibleKeys.includes(c.key)).map(col => (
            <button
              key={col.key}
              onClick={() => toggle(col.key)}
              className="w-full flex items-center gap-2 px-2 py-1.5 rounded text-xs text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
            >
              <Plus className="h-3 w-3 shrink-0" />
              {col.label}
            </button>
          ))}
        </div>
        <div className="mt-3 pt-2 border-t flex justify-between">
          <button onClick={() => onChange(DEFAULT_COL_KEYS)} className="text-[10px] text-muted-foreground hover:text-foreground">Reset</button>
          <button onClick={() => onChange(ALL_COLUMNS.map(c => c.key))} className="text-[10px] text-muted-foreground hover:text-foreground">Show all</button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

// ── Date/time filter popover ──────────────────────────────────────────────────

const DATE_FIELDS = [
  { value: 'created_at',        label: 'Created (First Weight)' },
  { value: 'gross_weight_date', label: 'Gross Weight Date' },
  { value: 'tare_weight_date',  label: 'Tare Weight Date (2nd)' },
  { value: 'updated_at',        label: 'Last Updated' },
];

interface DateFilter {
  dateField: string;
  dateFrom: string;
  dateTo: string;
  timeFrom: string;
  timeTo: string;
}

function DateRangeFilter({ value, onChange }: { value: DateFilter; onChange: (v: DateFilter) => void }) {
  const hasFilter = value.dateFrom || value.dateTo;

  const set = (patch: Partial<DateFilter>) => onChange({ ...value, ...patch });

  const clear = () => onChange({ dateField: 'created_at', dateFrom: '', dateTo: '', timeFrom: '', timeTo: '' });

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant={hasFilter ? 'default' : 'outline'} size="sm" className="gap-2 text-xs h-8 font-medium">
          <CalendarRange className="h-3.5 w-3.5" />
          Date Range
          {hasFilter && <Badge variant="secondary" className="text-[10px] px-1.5 py-0 font-bold bg-white/20 text-white">active</Badge>}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-4" align="start">
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div className="text-xs font-bold uppercase tracking-widest text-muted-foreground">Date Range Filter</div>
            {hasFilter && (
              <button onClick={clear} className="text-[10px] text-muted-foreground hover:text-destructive flex items-center gap-1">
                <X className="h-3 w-3" /> Clear
              </button>
            )}
          </div>

          {/* Date field selector */}
          <div className="space-y-1.5">
            <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Filter by</label>
            <Select value={value.dateField} onValueChange={v => set({ dateField: v })}>
              <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                {DATE_FIELDS.map(f => <SelectItem key={f.value} value={f.value} className="text-xs">{f.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>

          {/* Date range */}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">From date</label>
              <Input type="date" value={value.dateFrom} onChange={e => set({ dateFrom: e.target.value })} className="h-8 text-xs" />
            </div>
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">To date</label>
              <Input type="date" value={value.dateTo} onChange={e => set({ dateTo: e.target.value })} className="h-8 text-xs" />
            </div>
          </div>

          {/* Time range */}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">From time</label>
              <Input type="time" value={value.timeFrom} onChange={e => set({ timeFrom: e.target.value })} className="h-8 text-xs font-mono" />
            </div>
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">To time</label>
              <Input type="time" value={value.timeTo} onChange={e => set({ timeTo: e.target.value })} className="h-8 text-xs font-mono" />
            </div>
          </div>

          {/* Quick presets */}
          <div className="flex flex-wrap gap-1.5 pt-1 border-t">
            {[
              { label: 'Today', fn: () => { const d = new Date().toISOString().slice(0,10); set({ dateFrom: d, dateTo: d, timeFrom: '', timeTo: '' }); } },
              { label: 'This week', fn: () => {
                const now = new Date();
                const mon = new Date(now); mon.setDate(now.getDate() - now.getDay() + 1);
                set({ dateFrom: mon.toISOString().slice(0,10), dateTo: now.toISOString().slice(0,10), timeFrom: '', timeTo: '' });
              }},
              { label: 'This month', fn: () => {
                const now = new Date();
                const first = new Date(now.getFullYear(), now.getMonth(), 1);
                set({ dateFrom: first.toISOString().slice(0,10), dateTo: now.toISOString().slice(0,10), timeFrom: '', timeTo: '' });
              }},
            ].map(p => (
              <button key={p.label} onClick={p.fn}
                className="text-[10px] px-2 py-1 rounded border border-border hover:bg-muted transition-colors font-medium">
                {p.label}
              </button>
            ))}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  );
}

// ── Pagination control ────────────────────────────────────────────────────────



const PAYMENT_METHODS = ['Cash', 'Mpesa', 'Bank Deposit', 'Debt'];

// ── Main component ────────────────────────────────────────────────────────────

export default function TransactionsList() {
  const { token, role } = useAuth();

  // Filters
  const [search, setSearch]               = useState('');
  const [status, setStatus]               = useState('');
  const [paymentStatus, setPaymentStatus] = useState('');
  const [weightType, setWeightType]       = useState('');
  const [dateFilter, setDateFilter]       = useState<DateFilter>({
    dateField: 'created_at', dateFrom: '', dateTo: '', timeFrom: '', timeTo: '',
  });

  const [columnFilters, setColumnFilters] = useState<Record<string, string>>({});
  const [ordering, setOrdering] = useState('-created_at');

  // Pagination
  const [page, setPage]         = useState(1);
  const [pageSize, setPageSize] = useState(10);

  // Column picker
  const [visibleKeys, setVisibleKeys] = useState<string[]>(loadColumns);
  const handleColumnsChange = useCallback((keys: string[]) => {
    setVisibleKeys(keys);
    saveColumns(keys);
  }, []);

  // Receipt
  const [receiptTx, setReceiptTx]     = useState<ReceiptTransaction | null>(null);
  const [receiptOpen, setReceiptOpen] = useState(false);

  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [bulkAction, setBulkAction] = useState<BulkAction | ''>('');
  const [bulkRunning, setBulkRunning] = useState(false);
  const [paymentMethod, setPaymentMethod] = useState('Cash');
  const [paymentReference, setPaymentReference] = useState('');
  const { toast } = useToast();
  const queryClient = useQueryClient();

  // Search debounce
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const debounceRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => {
    clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => { setDebouncedSearch(search); setPage(1); }, 380);
    return () => clearTimeout(debounceRef.current);
  }, [search]);

  // Reset page on filter change
  useEffect(() => { setPage(1); }, [status, paymentStatus, weightType, dateFilter, columnFilters, ordering]);

  // Build query params
  const params = useMemo(() => {
    const p: Record<string, string> = {
      page: String(page),
      page_size: String(pageSize),
    };
    if (status)             p.status         = status;
    if (paymentStatus)      p.payment_status  = paymentStatus;
    if (weightType)         p.weight_type     = weightType;
    if (debouncedSearch)    p.search          = debouncedSearch;
    if (dateFilter.dateFrom) {
      p.date_field = dateFilter.dateField;
      p.date_from  = dateFilter.dateFrom;
      if (dateFilter.timeFrom) p.time_from = dateFilter.timeFrom;
    }
    if (dateFilter.dateTo) {
      p.date_field = dateFilter.dateField;
      p.date_to    = dateFilter.dateTo;
      if (dateFilter.timeTo)  p.time_to   = dateFilter.timeTo;
    }
    Object.entries(columnFilters).forEach(([key, value]) => { if (value) p[`column.${key}`] = value; });
    p.ordering = ordering;
    return p;
  }, [columnFilters, ordering, page, pageSize, status, paymentStatus, weightType, debouncedSearch, dateFilter]);

  const qk = ['transactions', token ?? 'anonymous', params];
  const { data, isLoading, error: listError } = useQuery({
    queryKey: qk,
    queryFn: async () => {
      const qs = new URLSearchParams(params).toString();
      const res = await fetch(`/api/commercial-weighbridge/transactions/?${qs}`, {
        headers: { Authorization: `Token ${token}` },
      });
      if (!res.ok) {
        throw await apiErrorFromResponse(
          res,
          'We could not load the transaction log. Refresh the page and try again.',
        );
      }
      return res.json();
    },
    enabled: !!token,
    staleTime: 30_000,
  });

  const rows: any[]  = data?.results ?? [];
  const totalCount   = data?.count ?? 0;
  const visibleCols  = ALL_COLUMNS.filter(c => visibleKeys.includes(c.key)).sort((a, b) => visibleKeys.indexOf(a.key) - visibleKeys.indexOf(b.key));
  const selectedRowSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const selectedRows = useMemo(() => rows.filter((row) => selectedRowSet.has(row.id)), [rows, selectedRowSet]);
  const allPageIds = useMemo(() => rows.map((row) => row.id), [rows]);
  const allPageSelected = allPageIds.length > 0 && allPageIds.every((id) => selectedRowSet.has(id));
  const somePageSelected = allPageIds.some((id) => selectedRowSet.has(id));

  const hasDateFilter = dateFilter.dateFrom || dateFilter.dateTo;
  const activeFilterCount = [status, paymentStatus, weightType, hasDateFilter ? '1' : '', ...Object.values(columnFilters)].filter(Boolean).length;

  const eligibleRowsByAction = useMemo(() => ({
    approve: selectedRows.filter((row) => CAN_APPROVE.includes(role) && canApproveTransaction(row)),
    recall: selectedRows.filter((row) => CAN_RECALL.includes(role) && canRecallTransaction(row)),
    receive_payment: selectedRows.filter((row) => CAN_RECEIVE_PAYMENT.includes(role) && canReceivePaymentTransaction(row)),
  }), [role, selectedRows]);

  // ── Bulk actions ─────────────────────────────────────────────────────────────

  const requestTransactionAction = useCallback(async (txId: number, action: 'approve' | 'recall') => {
    const res = await fetch(`/api/commercial-weighbridge/transactions/${txId}/${action}/`, {
      method: 'POST',
      headers: { Authorization: `Token ${token}`, 'Content-Type': 'application/json' },
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body?.error ?? res.statusText);
    return body;
  }, [token]);

  const requestReceivePayment = useCallback(async (txId: number, method: string, reference: string) => {
    const res = await fetch(`/api/commercial-weighbridge/transactions/${txId}/receive-payment/`, {
      method: 'POST',
      headers: { Authorization: `Token ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ method, reference }),
    });
    const body = await readPaymentResponse(res);
    return body;
  }, [token]);

  useEffect(() => {
    setSelectedIds((current) => { const next = current.filter((id) => allPageIds.includes(id)); return next.length === current.length ? current : next; });
  }, [allPageIds]);

  const toggleSelected = useCallback((txId: number, checked: boolean) => {
    setSelectedIds((current) => (
      checked ? Array.from(new Set([...current, txId])) : current.filter((id) => id !== txId)
    ));
  }, []);

  const toggleSelectAllPage = useCallback((checked: boolean) => {
    setSelectedIds(checked ? allPageIds : []);
  }, [allPageIds]);

  const canBulkRun = useMemo(() => {
    if (!bulkAction || selectedRows.length === 0) return false;
    if (bulkAction === 'approve') return eligibleRowsByAction.approve.length > 0;
    if (bulkAction === 'recall') return eligibleRowsByAction.recall.length > 0;
    if (bulkAction === 'receive_payment') return eligibleRowsByAction.receive_payment.length > 0;
    return false;
  }, [bulkAction, eligibleRowsByAction, selectedRows.length]);

  useEffect(() => {
    if (!bulkAction) return;
    if (!canBulkRun) {
      setBulkAction('');
    }
  }, [bulkAction, canBulkRun]);

  const runBulkAction = useCallback(async () => {
    if (!bulkAction || selectedRows.length === 0) return;

    const eligibleRows =
      bulkAction === 'approve'
        ? eligibleRowsByAction.approve
        : bulkAction === 'recall'
          ? eligibleRowsByAction.recall
          : eligibleRowsByAction.receive_payment;

    if (eligibleRows.length === 0) {
      toast({ title: 'No eligible records', description: 'The selected transactions do not match the chosen action.', variant: 'destructive' });
      return;
    }

    setBulkRunning(true);
    let successCount = 0;
    let failedCount = 0;
    let paymentPendingCount = 0;

    for (const row of eligibleRows) {
      try {
        if (bulkAction === 'receive_payment') {
          await requestReceivePayment(row.id, paymentMethod, paymentReference);
        } else {
          const result = await requestTransactionAction(row.id, bulkAction);
          if (bulkAction === 'approve' && result.payment_pending) paymentPendingCount += 1;
        }
        successCount += 1;
      } catch {
        failedCount += 1;
      }
    }

    setBulkRunning(false);
    setSelectedIds([]);
    setBulkAction('');
    setPaymentMethod('Cash');
    setPaymentReference('');
    queryClient.invalidateQueries({ queryKey: ['transactions'] });

    if (failedCount === 0) {
      toast({
        title: bulkAction === 'approve'
          ? 'Bulk approval completed'
          : bulkAction === 'recall'
            ? 'Bulk recall completed'
            : 'Bulk payment update completed',
        description: `${successCount} transaction${successCount === 1 ? '' : 's'} updated successfully.${paymentPendingCount ? ` Payment is still pending on ${paymentPendingCount}; use Receive Payment to record it.` : ''}`,
      });
      return;
    }

    toast({
      title: 'Bulk action completed with exceptions',
      description: `${successCount} succeeded, ${failedCount} failed.${paymentPendingCount ? ` Payment is still pending on ${paymentPendingCount}.` : ''}`,
      variant: failedCount === eligibleRows.length ? 'destructive' : undefined,
    });
  }, [bulkAction, eligibleRowsByAction, paymentMethod, paymentReference, queryClient, requestReceivePayment, requestTransactionAction, selectedRows.length, toast]);

  const handleExportCSV = useCallback(() => {
    const qs = new URLSearchParams(params);
    qs.delete('page');
    qs.delete('page_size');
    const url = `/api/commercial-weighbridge/transactions/export/csv/?${qs.toString()}`;
    fetch(url, { headers: { Authorization: `Token ${token}` } })
      .then(r => r.blob())
      .then(blob => {
        const blobUrl = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = blobUrl;
        a.setAttribute('download', 'transactions.csv');
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(blobUrl);
      })
      .catch(() => toast({ title: 'Export failed', variant: 'destructive' }));
  }, [params, token, toast]);

  return <ERPListingScope>{(
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 border-b pb-4">
        <div>
          <ERPPageTitle className="text-2xl font-bold tracking-tight">Transaction Log</ERPPageTitle>
          {totalCount > 0 && (
            <p className="text-xs text-muted-foreground mt-0.5 font-mono">
              {totalCount.toLocaleString()} total records
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2 shrink-0">
          <ERPListingActions><Link href="/weighbridge/weighment-entry">
            <Button variant="outline" size="sm" className="gap-1.5 font-bold uppercase tracking-wide text-xs">
              <Scale className="h-3.5 w-3.5" /> Weighment Entry
            </Button>
          </Link></ERPListingActions>
          {CAN_EXPORT.includes(role) && (
            <ERPListingActions><Button variant="outline" size="sm" className="gap-1.5 font-bold uppercase tracking-wide text-xs" onClick={handleExportCSV}>
              <Download className="h-3.5 w-3.5" /> Export CSV
            </Button></ERPListingActions>
          )}
        </div>
      </div>
<ERPToolbarDock />

      {/* Filter bar */}
      <ERPFilterBar searchSlot={<Input
              placeholder="Search ID, vehicle type, plate, customer, item, driver…"
              value={search}
              onChange={e => setSearch(e.target.value)}
              className="flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground/60 font-mono"
            />} filterSlot={<>
        {/* Primary filters row */}
        <div className="flex flex-wrap items-center gap-0 divide-x divide-border">
          {/* Status */}
          <div className="flex items-center px-3 py-2 min-w-[140px]">
            <Select value={status} onValueChange={v => setStatus(v === '__all__' ? '' : v)}>
              <SelectTrigger className="h-8 border-0 shadow-none focus:ring-0 text-xs font-medium">
                <SelectValue placeholder="All Statuses" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__all__" className="text-xs">All Statuses</SelectItem>
                <SelectItem value="Draft" className="text-xs">Draft</SelectItem>
                <SelectItem value="In Progress" className="text-xs">In Progress - Awaiting Approval</SelectItem>
                <SelectItem value="Recalled" className="text-xs">Recalled</SelectItem>
                <SelectItem value="Rejected" className="text-xs">Rejected</SelectItem>
                <SelectItem value="Completed" className="text-xs">Completed</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Payment */}
          <div className="flex items-center px-3 py-2 min-w-[140px]">
            <Select value={paymentStatus} onValueChange={v => setPaymentStatus(v === '__all__' ? '' : v)}>
              <SelectTrigger className="h-8 border-0 shadow-none focus:ring-0 text-xs font-medium">
                <SelectValue placeholder="All Payments" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__all__" className="text-xs">All Payments</SelectItem>
                <SelectItem value="Pending" className="text-xs">Pending</SelectItem>
                <SelectItem value="Paid" className="text-xs">Paid</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Weight type */}
          <div className="flex items-center px-3 py-2 min-w-[130px]">
            <Select value={weightType} onValueChange={v => setWeightType(v === '__all__' ? '' : v)}>
              <SelectTrigger className="h-8 border-0 shadow-none focus:ring-0 text-xs font-medium">
                <SelectValue placeholder="All Types" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__all__" className="text-xs">All Types</SelectItem>
                <SelectItem value="First Weight" className="text-xs">First Weight</SelectItem>
                <SelectItem value="Second Weight" className="text-xs">Second Weight</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Search */}
          <div className="flex items-center gap-2 px-3 py-2 flex-1 min-w-[200px]">
            <Search className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
            <></>
            {search && (
              <button onClick={() => setSearch('')} className="text-muted-foreground hover:text-foreground">
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Toolbar buttons */}
          <div className="flex items-center gap-2 px-3 py-2">


            {activeFilterCount > 0 && (
              <Button
                variant="ghost" size="sm"
                className="h-8 text-xs text-muted-foreground hover:text-destructive gap-1"
                onClick={() => { setColumnFilters({}); setStatus(''); setPaymentStatus(''); setWeightType(''); setDateFilter({ dateField: 'created_at', dateFrom: '', dateTo: '', timeFrom: '', timeTo: '' }); setSearch(''); }}
              >
                <X className="h-3 w-3" /> Clear filters
                <Badge variant="secondary" className="text-[10px] px-1 py-0">{activeFilterCount}</Badge>
              </Button>
            )}
          </div>
        </div>

        {/* Active filter pills */}
        {(hasDateFilter || status || paymentStatus || weightType) && (
          <div className="flex flex-wrap gap-1.5 px-3 pb-2 pt-0 border-t">
            {status && (
              <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wide bg-muted px-2 py-0.5 rounded-full border">
                Status: {status}
                <button onClick={() => setStatus('')}><X className="h-2.5 w-2.5" /></button>
              </span>
            )}
            {paymentStatus && (
              <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wide bg-muted px-2 py-0.5 rounded-full border">
                Payment: {paymentStatus}
                <button onClick={() => setPaymentStatus('')}><X className="h-2.5 w-2.5" /></button>
              </span>
            )}
            {weightType && (
              <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wide bg-muted px-2 py-0.5 rounded-full border">
                Type: {weightType === 'First Weight' ? '1st' : '2nd'}
                <button onClick={() => setWeightType('')}><X className="h-2.5 w-2.5" /></button>
              </span>
            )}
            {hasDateFilter && (
              <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wide bg-muted px-2 py-0.5 rounded-full border">
                {DATE_FIELDS.find(f => f.value === dateFilter.dateField)?.label}: {dateFilter.dateFrom}{dateFilter.dateFrom && dateFilter.dateTo ? ' → ' : ''}{dateFilter.dateTo}
                {dateFilter.timeFrom || dateFilter.timeTo ? ` (${dateFilter.timeFrom || '00:00'}–${dateFilter.timeTo || '23:59'})` : ''}
                <button onClick={() => setDateFilter(prev => ({ ...prev, dateFrom: '', dateTo: '', timeFrom: '', timeTo: '' }))}>
                  <X className="h-2.5 w-2.5" />
                </button>
              </span>
            )}
          </div>
        )}
       </>}  toolsSlot={<><DateRangeFilter value={dateFilter} onChange={setDateFilter} /><ColumnPicker visibleKeys={visibleKeys} onChange={handleColumnsChange} /><Popover><PopoverTrigger asChild><Button type="button" variant="outline">Bulk actions ({selectedIds.length})</Button></PopoverTrigger><PopoverContent align="end" className="max-h-[70vh] w-[min(32rem,calc(100vw-2rem))] overflow-y-auto"><div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="text-xs font-medium text-muted-foreground">
            {selectedIds.length > 0 ? `${selectedIds.length} selected on this page` : 'Select rows to run bulk actions'}
          </div>
          {selectedIds.length > 0 && (
            <div className="text-xs text-muted-foreground">
              {eligibleRowsByAction.approve.length > 0 ? `${eligibleRowsByAction.approve.length} approvable` : null}
              {eligibleRowsByAction.approve.length > 0 && (eligibleRowsByAction.recall.length > 0 || eligibleRowsByAction.receive_payment.length > 0) ? ' · ' : null}
              {eligibleRowsByAction.recall.length > 0 ? `${eligibleRowsByAction.recall.length} recallable` : null}
              {eligibleRowsByAction.recall.length > 0 && eligibleRowsByAction.receive_payment.length > 0 ? ' · ' : null}
              {eligibleRowsByAction.receive_payment.length > 0 ? `${eligibleRowsByAction.receive_payment.length} payable` : null}
              {eligibleRowsByAction.approve.length === 0 && eligibleRowsByAction.recall.length === 0 && eligibleRowsByAction.receive_payment.length === 0 ? 'No valid actions for the current selection' : null}
            </div>
          )}
          {selectedIds.length > 0 && (
            <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={() => setSelectedIds([])}>
              Clear Selection
            </Button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select value={bulkAction || '__none__'} onValueChange={(value) => setBulkAction(value === '__none__' ? '' : (value as BulkAction))}>
            <SelectTrigger className="h-8 w-[190px] text-xs">
              <SelectValue placeholder="Choose bulk action" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none__" className="text-xs">Choose bulk action</SelectItem>
              {BULK_ACTIONS.filter((action) => (
                (action.value === 'approve' && CAN_APPROVE.includes(role))
                || (action.value === 'recall' && CAN_RECALL.includes(role))
                || (action.value === 'receive_payment' && CAN_RECEIVE_PAYMENT.includes(role))
              )).map((action) => (
                <SelectItem
                  key={action.value}
                  value={action.value}
                  className="text-xs"
                  disabled={
                    action.value === 'approve'
                      ? eligibleRowsByAction.approve.length === 0
                      : action.value === 'recall'
                        ? eligibleRowsByAction.recall.length === 0
                        : eligibleRowsByAction.receive_payment.length === 0
                  }
                >
                  {action.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {bulkAction === 'receive_payment' && (
            <>
              <Select value={paymentMethod} onValueChange={setPaymentMethod}>
                <SelectTrigger className="h-8 w-[150px] text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {PAYMENT_METHODS.map((method) => (
                    <SelectItem key={method} value={method} className="text-xs">{method}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Input
                value={paymentReference}
                onChange={(e) => setPaymentReference(e.target.value)}
                placeholder="Reference"
                className="h-8 w-[160px] text-xs font-mono"
              />
            </>
          )}
          <Button size="sm" className="h-8 text-xs font-bold uppercase tracking-wide" disabled={!canBulkRun || bulkRunning} onClick={runBulkAction}>
            {bulkRunning ? 'Running…' : 'Run'}
          </Button>
        </div>
      </div></PopoverContent></Popover></>} />



      {listError && <p role="alert" className="rounded border border-destructive/40 p-3 text-sm text-destructive">{formatApiError(listError)}</p>}
      {/* Table */}
      <div className="bg-card rounded-lg border shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <Table className="min-w-max">
            <TableHeader>
              <TableRow className="bg-muted/50 hover:bg-muted/50">
                <TableHead className="h-11 w-12 px-3 text-center align-middle">
                  <Checkbox
                    checked={allPageSelected ? true : somePageSelected ? 'indeterminate' : false}
                    onCheckedChange={(checked) => toggleSelectAllPage(checked === true)}
                    aria-label="Select all rows on this page"
                  />
                </TableHead>
                {visibleCols.map(col => (
                  <TableHead
                    key={col.key}
                    style={{ width: col.width }}
                    className={`h-11 px-3 align-middle text-[10px] font-bold uppercase tracking-widest whitespace-nowrap ${col.align === 'right' ? 'text-right' : col.align === 'center' ? 'text-center' : 'text-left'}`}
                  >
                    <button type="button" onClick={() => setOrdering(ordering === col.key ? `-${col.key}` : col.key)} aria-label={`Sort by ${col.label}`}>
                      {col.label}{ordering.replace('-', '') === col.key ? (ordering.startsWith('-') ? ' ↓' : ' ↑') : ' ↕'}
                    </button>
                  </TableHead>
                ))}
                {/* Action columns always visible */}
                <TableHead className="h-11 w-12 px-2 text-center align-middle text-[10px] font-bold uppercase tracking-widest">Rcpt</TableHead>
              </TableRow>
              <TableRow>
                <TableHead />
                {visibleCols.map(col => {
                  const numeric = ['id', 'gross_weight', 'tare_weight', 'net_weight', 'charge'].includes(col.key);
                  const date = ['created_at', 'updated_at', 'gross_weight_date', 'tare_weight_date'].includes(col.key);
                  const comparisons = numeric || date ? ['gte', 'lte'] : ['icontains'];
                  return <TableHead key={col.key} className="px-2 py-1 align-top">
                    {comparisons.map(comparison => {
                      const key = `${col.key}.${comparison}`;
                      return <Input key={key} aria-label={`Filter ${col.label} ${comparison === 'gte' ? 'minimum' : comparison === 'lte' ? 'maximum' : 'contains'}`}
                        type={date ? 'datetime-local' : numeric ? 'number' : 'text'} step={numeric ? 'any' : undefined}
                        placeholder={comparison === 'gte' ? 'Min' : comparison === 'lte' ? 'Max' : `Filter ${col.label}`}
                        className="h-7 min-w-[100px] text-xs mb-1" value={columnFilters[key] || ''}
                        onChange={event => setColumnFilters(previous => ({ ...previous, [key]: event.target.value }))} />;
                    })}
                  </TableHead>;
                })}
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {isLoading ? (
                Array.from({ length: pageSize > 10 ? 8 : 5 }).map((_, i) => (
                  <TableRow key={i}>
                    <TableCell className="px-3 py-3 align-middle" />
                    {visibleCols.map(c => (
                      <TableCell key={c.key} className="px-3 py-3 align-middle">
                        <div className="h-4 bg-muted/60 rounded animate-pulse" style={{ width: c.width ? parseInt(c.width) - 8 : 80 }} />
                      </TableCell>
                    ))}
                    <TableCell className="px-2 py-3 align-middle" />
                  </TableRow>
                ))
              ) : rows.length ? (
                rows.map(t => (
                  <TableRow key={t.id} className="hover:bg-muted/30 transition-colors">
                    <TableCell className="px-3 py-2.5 text-center align-middle">
                      <Checkbox
                        checked={selectedRowSet.has(t.id)}
                        onCheckedChange={(checked) => toggleSelected(t.id, checked === true)}
                        aria-label={`Select transaction ${t.id}`}
                      />
                    </TableCell>
                    {visibleCols.map(col => (
                      <TableCell
                        key={col.key}
                        className={`px-3 py-2.5 align-middle ${col.align === 'right' ? 'text-right' : col.align === 'center' ? 'text-center' : 'text-left'}`}
                      >
                        {col.render(t)}
                      </TableCell>
                    ))}
                    {/* Receipt */}
                    <TableCell className="px-2 py-2.5 text-center align-middle">
                      {(() => {
                        const canPrintReceipt = t.status === 'In Progress' || t.status === 'Completed';
                        return (
                      <button
                        onClick={() => { setReceiptTx(t); setReceiptOpen(true); }}
                        title="Print receipt"
                        disabled={!canPrintReceipt}
                        className="inline-flex items-center justify-center h-6 w-6 rounded hover:bg-muted text-muted-foreground hover:text-foreground transition-colors disabled:opacity-30 disabled:hover:bg-transparent"
                      >
                        <Printer className="h-3.5 w-3.5" />
                      </button>
                        );
                      })()}
                    </TableCell>
                  </TableRow>
                ))
              ) : (
                <TableRow>
                  <TableCell
                    colSpan={visibleCols.length + 2}
                    className="px-3 py-16 text-center font-mono text-sm text-muted-foreground"
                  >
                    No matching transaction records.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>

        {/* Pagination */}
        <Pagination
          page={page}
          pageSize={pageSize}
          totalCount={totalCount}
          onPage={setPage}
          onPageSize={setPageSize}
        />
      </div>

      {/* Receipt dialog */}
      <ReceiptDialog
        transaction={receiptTx}
        open={receiptOpen}
        onOpenChange={setReceiptOpen}
        token={token}
      />
    </div>
  )}</ERPListingScope>;
}

// ── Create Transaction Dialog ─────────────────────────────────────────────────

function CreateTransactionDialog({ onCreated }: { onCreated?: () => void }) {
  const { token } = useAuth();
  const [open, setOpen] = useState(false);
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const [branchId, setBranchId]         = useState('');
  const [operationTypeId, setOperationTypeId] = useState('');
  const [customerId, setCustomerId]     = useState('');
  const [vehicleId, setVehicleId]       = useState('');
  const [itemId, setItemId]             = useState('');
  const [vehicleTypeId, setVehicleTypeId] = useState('');
  const [weightType, setWeightType]     = useState<'First Weight' | 'Second Weight'>('First Weight');
  const [grossWeight, setGrossWeight]   = useState('');
  const [destination, setDestination]   = useState('');
  const [paymentMode, setPaymentMode]   = useState('Cash');
  const [paymentStatus, setPaymentStatus] = useState('Pending');
  const [manualCapture, setManualCapture] = useState(false);
  const [weightReason, setWeightReason] = useState('');
  const [submitting, setSubmitting]     = useState(false);

  const fetchList = async (url: string) => {
    const res = await fetch(url, { headers: { Authorization: `Token ${token}` } });
    const json = await res.json();
    return Array.isArray(json) ? json : json?.results ?? [];
  };

  const { data: branches = [] }  = useQuery({ queryKey: ERP_BRANCHES_QUERY_KEY, queryFn: () => fetchErpBranches(token!), enabled: open && !!token });
  const { data: operationTypes = [] } = useQuery({ queryKey: ['dlg-operation-types'], queryFn: () => fetchList('/api/commercial-weighbridge/weighing-operation-types/'), enabled: open });
  const { data: customers = [] } = useQuery({ queryKey: ['dlg-customers'], queryFn: () => fetchList('/api/commercial-weighbridge/customers/?search='), enabled: open });
  const { data: vehicles = [] }  = useQuery({ queryKey: ['dlg-vehicles', customerId], queryFn: () => fetchList(`/api/commercial-weighbridge/vehicles/${customerId ? `?customer_id=${customerId}` : ''}`), enabled: open && !!customerId });
  const { data: itemsRaw }       = useQuery({ queryKey: ['dlg-items'], queryFn: () => fetchList('/api/commercial-weighbridge/items/'), enabled: open });
  const items = Array.isArray(itemsRaw) ? itemsRaw : (itemsRaw as any)?.results ?? [];

  const reset = () => {
    setBranchId(''); setCustomerId(''); setVehicleId(''); setItemId('');
    setVehicleTypeId(''); setOperationTypeId(''); setWeightType('First Weight'); setGrossWeight('');
    setDestination(''); setPaymentMode('Cash'); setPaymentStatus('Pending');
    setManualCapture(false); setWeightReason('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!branchId || !customerId || !vehicleId) {
      toast({ title: 'Missing fields', description: 'Branch, customer and vehicle are required.', variant: 'destructive' });
      return;
    }
    setSubmitting(true);
    const payload: Record<string, unknown> = {
      branch: +branchId, customer: +customerId, vehicle: +vehicleId,
      weight_type: weightType, payment_mode: paymentMode, payment_status: paymentStatus,
      destination, manual_weight_capture: manualCapture,
    };
    if (operationTypeId) payload.operation_type = +operationTypeId;
    if (itemId)          payload.item         = +itemId;
    if (vehicleTypeId)   payload.vehicle_type = +vehicleTypeId;
    if (grossWeight)     payload.gross_weight = +grossWeight;
    if (manualCapture && weightReason) payload.weight_reason = weightReason;

    try {
      const res = await fetch('/api/commercial-weighbridge/transactions/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw await apiErrorFromResponse(res, 'The transaction could not be saved.');
      toast({ title: 'Transaction logged successfully' });
      queryClient.invalidateQueries({ queryKey: ['transactions'] });
      onCreated?.();
      setOpen(false);
      reset();
    } catch (err: any) {
      toast({ title: 'Could not log transaction', description: formatApiError(err, 'Check the required fields and try again.'), variant: 'destructive' });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" className="gap-1.5 font-bold uppercase tracking-wide text-xs">
          <Plus className="h-3.5 w-3.5" /> New Transaction
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-[540px] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="font-bold uppercase tracking-widest text-sm">Log Transaction</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4 pt-2">

          {/* Operation type */}
          <div className="space-y-1.5">
            <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Operation Type</label>
            <Select value={operationTypeId} onValueChange={v => {
              setOperationTypeId(v);
              const selected = (operationTypes as any[]).find((row: any) => String(row.id) === v);
              setWeightType((selected?.legacy_weight_type ?? 'First Weight') as 'First Weight' | 'Second Weight');
            }}>
              <SelectTrigger><SelectValue placeholder="Select operation type…" /></SelectTrigger>
              <SelectContent>
                {(operationTypes as any[]).filter((row: any) => row.is_active).map((row: any) => (
                  <SelectItem key={row.id} value={String(row.id)}>{row.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Branch */}
          <div className="space-y-1.5">
            <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Branch *</label>
            <Select value={branchId} onValueChange={setBranchId} required>
              <SelectTrigger><SelectValue placeholder="Select branch…" /></SelectTrigger>
              <SelectContent>
                {(branches as any[]).map((b: any) => <SelectItem key={b.id} value={String(b.id)}>{b.name}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>

          {/* Customer */}
          <div className="space-y-1.5">
            <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Customer *</label>
            <Select value={customerId} onValueChange={v => { setCustomerId(v); setVehicleId(''); }}>
              <SelectTrigger><SelectValue placeholder="Select customer…" /></SelectTrigger>
              <SelectContent>
                {(customers as any[]).map((c: any) => <SelectItem key={c.id} value={String(c.id)}>{c.name}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>

          {/* Vehicle */}
          <div className="space-y-1.5">
            <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Vehicle *</label>
            <Select value={vehicleId} onValueChange={v => {
              setVehicleId(v);
              const veh = (vehicles as any[]).find((x: any) => String(x.id) === v);
              if (veh?.vehicle_type) setVehicleTypeId(String(veh.vehicle_type));
            }} disabled={!customerId}>
              <SelectTrigger><SelectValue placeholder={customerId ? 'Select vehicle…' : 'Select customer first'} /></SelectTrigger>
              <SelectContent>
                {(vehicles as any[]).map((v: any) => (
                  <SelectItem key={v.id} value={String(v.id)}>
                    {v.number_plate}{v.vehicle_type_name ? ` — ${v.vehicle_type_name}` : ''}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Item */}
          <div className="space-y-1.5">
            <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Item / Commodity</label>
            <Select value={itemId} onValueChange={setItemId}>
              <SelectTrigger><SelectValue placeholder="Select item (optional)" /></SelectTrigger>
              <SelectContent>
                {(items as any[]).map((i: any) => <SelectItem key={i.id} value={String(i.id)}>{i.name}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>

          {/* Weight + destination */}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">
                {weightType === 'First Weight' ? 'Gross Weight (kg)' : 'Tare Weight (kg)'}
              </label>
              <Input type="number" min={0} placeholder="e.g. 12500" value={grossWeight}
                onChange={e => setGrossWeight(e.target.value)} className="font-mono" />
            </div>
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Destination</label>
              <Input placeholder="e.g. Nairobi CBD" value={destination} onChange={e => setDestination(e.target.value)} />
            </div>
          </div>

          {/* Payment */}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Payment Mode</label>
              <Select value={paymentMode} onValueChange={setPaymentMode}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  {['Cash', 'Mpesa', 'Bank Deposit', 'Debt'].map(m => <SelectItem key={m} value={m}>{m}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Payment Status</label>
              <Select value={paymentStatus} onValueChange={setPaymentStatus}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="Pending">Pending</SelectItem>
                  <SelectItem value="Paid">Paid</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          {/* Manual capture */}
          <div className="flex items-center gap-3 p-3 rounded-md bg-muted/40 border border-border">
            <input type="checkbox" id="manual_capture" checked={manualCapture}
              onChange={e => setManualCapture(e.target.checked)} className="h-4 w-4 accent-primary" />
            <label htmlFor="manual_capture" className="text-sm font-medium cursor-pointer">
              Manual weight capture (indicator offline)
            </label>
          </div>

          {manualCapture && (
            <div className="space-y-1.5">
              <label className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">Weight Reason *</label>
              <Input placeholder="Reason for manual capture…" value={weightReason}
                onChange={e => setWeightReason(e.target.value)} required={manualCapture} />
            </div>
          )}

          <Button type="submit" className="w-full font-bold uppercase tracking-widest" disabled={submitting}>
            {submitting ? 'Logging…' : 'Log Transaction'}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
