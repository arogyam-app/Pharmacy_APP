<script setup>
import { computed, ref, watch } from 'vue'

import {
  downloadInventoryItemValue,
  fetchInventoryItemValue,
  searchInventoryPurchaseInvoices,
} from '@/api/reports'
import { updateInventoryValueBatch } from '@/api/inventory'
import ModalDialog from '@/components/ModalDialog.vue'
import { useDebounced } from '@/composables/useDebounced'

const categories = [
  { value: 'MEDICINE', label: 'Medicines', exportLabel: 'Medicine-wise Excel' },
  { value: 'GENERAL', label: 'General items', exportLabel: 'General item-wise Excel' },
]
const itemType = ref('MEDICINE')
const sort = ref('name_asc')
const query = ref('')
const debouncedQuery = useDebounced(query, 250)
const supplierFilter = ref('')
const invoiceFilter = ref('')
const invoiceQuery = ref('')
const debouncedInvoiceQuery = useDebounced(invoiceQuery, 250)
const invoiceOptions = ref([])
const page = ref(1)
const pageSize = ref(25)
const result = ref(null)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const editing = ref(null)
const saving = ref(false)
const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })

const pageCount = computed(() => Math.max(1, Math.ceil((result.value?.total || 0) / pageSize.value)))
const from = computed(() => result.value?.total ? (page.value - 1) * pageSize.value + 1 : 0)
const to = computed(() => Math.min(page.value * pageSize.value, result.value?.total || 0))
const supplierOptions = computed(() => result.value?.supplier_options || [])
const invoiceOptionsForFilter = computed(() => {
  const options = result.value?.invoice_options || []
  return supplierFilter.value
    ? options.filter((option) => option.supplier_id === supplierFilter.value)
    : options
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    result.value = await fetchInventoryItemValue({
      item_type: itemType.value,
      sort: sort.value,
      q: debouncedQuery.value.trim() || undefined,
      supplier_id: supplierFilter.value || undefined,
      invoice_id: invoiceFilter.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
  } catch (err) {
    result.value = null
    error.value = err.message
  } finally {
    loading.value = false
  }
}

async function loadInvoiceOptions() {
  if (!editing.value) return
  try {
    invoiceOptions.value = await searchInventoryPurchaseInvoices(
      debouncedInvoiceQuery.value.trim(),
      editing.value.assigned_purchase_invoice_id || editing.value.source_invoice_id,
    )
  } catch (err) {
    error.value = err.message
  }
}

async function exportCategory(category) {
  busy.value = true
  error.value = ''
  try {
    await downloadInventoryItemValue(category, query.value.trim(), sort.value, {
      supplierId: supplierFilter.value,
      invoiceId: invoiceFilter.value,
    })
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}

function selectCategory(category) {
  itemType.value = category
  page.value = 1
}

function changePageSize(event) {
  pageSize.value = Number(event.target.value)
  page.value = 1
}

function changeSupplierFilter(event) {
  supplierFilter.value = event.target.value
  invoiceFilter.value = ''
}

function startEdit(row) {
  error.value = ''
  invoiceQuery.value = ''
  invoiceOptions.value = []
  editing.value = {
    ...row,
    assigned_purchase_invoice_id: row.assigned_purchase_invoice_id || '',
    original_assigned_purchase_invoice_id: row.assigned_purchase_invoice_id || '',
    original_stock_units: row.stock_units,
    original_cost_value: row.cost_value,
    original_mrp_per_pack: row.mrp_per_pack,
    reason: '',
  }
  loadInvoiceOptions()
}

const stockChanged = computed(
  () => editing.value && Number(editing.value.stock_units) !== Number(editing.value.original_stock_units),
)

async function saveEdit() {
  if (!editing.value) return
  saving.value = true
  error.value = ''
  try {
    const payload = {
      brand_name: editing.value.item_name,
      pack_label: editing.value.pack,
    }
    if (Number(editing.value.cost_value) !== Number(editing.value.original_cost_value)) {
      payload.cost_value = String(editing.value.cost_value)
    }
    if (Number(editing.value.mrp_per_pack) !== Number(editing.value.original_mrp_per_pack)) {
      payload.mrp_per_pack = String(editing.value.mrp_per_pack)
    }
    if (
      editing.value.assigned_purchase_invoice_id !==
      editing.value.original_assigned_purchase_invoice_id
    ) {
      payload.assigned_purchase_invoice_id = editing.value.assigned_purchase_invoice_id || null
    }
    if (stockChanged.value) {
      payload.qty_available_units = String(editing.value.stock_units)
      payload.reason = editing.value.reason.trim()
    }
    await updateInventoryValueBatch(editing.value.batch_id, payload)
    editing.value = null
    await load()
  } catch (err) {
    error.value = err.message
  } finally {
    saving.value = false
  }
}

watch([itemType, sort, pageSize, debouncedQuery, supplierFilter, invoiceFilter], () => {
  if (page.value !== 1) page.value = 1
  else load()
}, { immediate: true })
watch([itemType, debouncedQuery], () => {
  supplierFilter.value = ''
  invoiceFilter.value = ''
})
watch(page, load)
watch(debouncedInvoiceQuery, loadInvoiceOptions)
</script>

<template>
  <section class="stack inventory-value">
    <header class="inventory-value__header">
      <div>
        <p class="eyebrow">Stock report</p>
        <h1>Inventory value at cost</h1>
      </div>
      <div class="toolbar">
        <button
          v-for="category in categories"
          :key="category.value"
          class="btn btn--sm"
          :disabled="busy"
          @click="exportCategory(category.value)"
        >
          {{ category.exportLabel }}
        </button>
      </div>
    </header>

    <p v-if="error" class="alert alert--error">{{ error }}</p>

    <div class="inventory-value__controls">
      <div class="segmented" role="tablist" aria-label="Inventory category">
        <button
          v-for="category in categories"
          :key="category.value"
          type="button"
          role="tab"
          :aria-selected="itemType === category.value"
          :class="{ 'segmented__item--active': itemType === category.value }"
          class="segmented__item"
          @click="selectCategory(category.value)"
        >
          {{ category.label }}
        </button>
      </div>

      <label class="field field--inline">
        <span>Search item</span>
        <input v-model="query" type="search" placeholder="Medicine or general item name" />
      </label>
      <label class="field field--inline">
        <span>Order by name</span>
        <select v-model="sort">
          <option value="name_asc">A to Z</option>
          <option value="name_desc">Z to A</option>
        </select>
      </label>
      <label class="field field--inline">
        <span>Supplier</span>
        <select :value="supplierFilter" @change="changeSupplierFilter">
          <option value="">All suppliers</option>
          <option v-for="supplier in supplierOptions" :key="supplier.id" :value="supplier.id">
            {{ supplier.name }}
          </option>
        </select>
      </label>
      <label class="field field--inline">
        <span>Supplier invoice</span>
        <select v-model="invoiceFilter">
          <option value="">All invoices</option>
          <option
            v-for="invoice in invoiceOptionsForFilter"
            :key="invoice.id"
            :value="invoice.id"
          >
            {{ invoice.supplier_invoice_no }} · {{ invoice.supplier_name }}
          </option>
        </select>
      </label>
      <label class="field field--inline">
        <span>Rows</span>
        <select :value="pageSize" @change="changePageSize">
          <option :value="25">25</option>
          <option :value="50">50</option>
          <option :value="100">100</option>
        </select>
      </label>
      <span class="muted small">Stock as at {{ result?.as_at || '—' }}</span>
    </div>

    <div class="inventory-value__summary">
      <div>
        <span class="muted small">Total inventory value</span>
        <strong>{{ currency.format(Number(result?.total_value || 0)) }}</strong>
      </div>
      <div>
        <span class="muted small">Batches with stock</span>
        <strong>{{ (result?.total || 0).toLocaleString('en-IN') }}</strong>
      </div>
    </div>

    <div class="table-wrap inventory-value__table">
      <table class="data">
        <thead>
          <tr>
            <th>Item name</th>
            <th>Pack</th>
            <th class="numeric">Stock in hand</th>
            <th class="numeric">Value at cost</th>
            <th>Batch</th>
            <th>Expiry date</th>
            <th class="numeric">MRP / pack</th>
            <th>Supplier</th>
            <th>Supplier invoice</th>
            <th v-if="itemType" class="actions">Action</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="10" class="muted">Loading inventory…</td>
          </tr>
          <tr v-else-if="!result?.rows.length">
            <td colspan="10" class="muted">No stock matches this search.</td>
          </tr>
          <tr v-for="row in result?.rows || []" :key="row.batch_id">
            <td>{{ row.item_name }}</td>
            <td>{{ row.pack || '—' }}</td>
            <td class="numeric">{{ Number(row.stock_units).toLocaleString('en-IN') }}</td>
            <td class="numeric">{{ currency.format(Number(row.cost_value)) }}</td>
            <td>{{ row.batch_no }}</td>
            <td>{{ row.expiry_date || 'No expiry' }}</td>
            <td class="numeric">{{ currency.format(Number(row.mrp_per_pack)) }}</td>
            <td>{{ row.supplier_name || '—' }}</td>
            <td>{{ row.supplier_invoice_no || '—' }}</td>
            <td class="actions"><button class="btn btn--sm" @click="startEdit(row)">Edit</button></td>
          </tr>
        </tbody>
      </table>
    </div>

    <footer class="inventory-value__pagination">
      <span class="muted small">{{ from }}–{{ to }} of {{ result?.total || 0 }}</span>
      <div class="toolbar">
        <button class="btn btn--sm" :disabled="loading || page <= 1" @click="page--">
          Previous
        </button>
        <span class="small">Page {{ page }} of {{ pageCount }}</span>
        <button class="btn btn--sm" :disabled="loading || page >= pageCount" @click="page++">
          Next
        </button>
      </div>
    </footer>

    <ModalDialog v-if="editing" title="Edit inventory batch" wide @close="editing = null">
      <form class="stack" @submit.prevent="saveEdit">
        <p class="muted small">
          {{ editing.batch_no }} · {{ editing.item_type === 'GENERAL' ? 'General item' : 'Medicine' }}
        </p>
        <p class="muted small">
          Reassigning the inventory invoice does not change posted purchase lines or invoice totals.
        </p>
        <div class="form-grid">
          <label class="field">
            <span>Item name</span>
            <input v-model.trim="editing.item_name" required maxlength="200" />
          </label>
          <label class="field">
            <span>Pack</span>
            <input v-model.trim="editing.pack" required maxlength="60" />
          </label>
          <label class="field">
            <span>Stock on hand (units)</span>
            <input v-model="editing.stock_units" type="number" min="0" step="0.001" required />
          </label>
          <label class="field">
            <span>Value at cost (INR)</span>
            <input v-model="editing.cost_value" type="number" min="0" step="0.01" required />
          </label>
          <label class="field">
            <span>MRP per pack (INR)</span>
            <input v-model="editing.mrp_per_pack" type="number" min="0.01" step="0.01" required />
          </label>
          <label class="field">
            <span>Search supplier or invoice</span>
            <input
              v-model="invoiceQuery"
              type="search"
              placeholder="Supplier, invoice, or document no."
            />
          </label>
          <label class="field">
            <span>Inventory invoice</span>
            <select v-model="editing.assigned_purchase_invoice_id">
              <option value="">Original source invoice</option>
              <option v-for="invoice in invoiceOptions" :key="invoice.id" :value="invoice.id">
                {{ invoice.supplier_name }} · {{ invoice.supplier_invoice_no }} · {{ invoice.doc_number }}
              </option>
            </select>
          </label>
        </div>
        <p class="muted small">
          Original source: {{ editing.supplier_name || 'No supplier' }} ·
          {{ editing.supplier_invoice_no || 'No invoice' }}
        </p>
        <label v-if="stockChanged" class="field">
          <span>Reason for stock adjustment</span>
          <input v-model.trim="editing.reason" required minlength="3" maxlength="200" />
        </label>
        <p class="muted small">Expiry date: {{ editing.expiry_date || 'Does not expire' }}</p>
        <p v-if="error" class="alert alert--error">{{ error }}</p>
        <div class="form-actions">
          <button class="btn btn--primary" type="submit" :disabled="saving">
            {{ saving ? 'Saving…' : 'Save changes' }}
          </button>
          <button class="btn" type="button" :disabled="saving" @click="editing = null">Cancel</button>
        </div>
      </form>
    </ModalDialog>
  </section>
</template>

<style scoped>
.inventory-value__header,
.inventory-value__controls,
.inventory-value__pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}

.inventory-value__header h1 {
  margin: 0;
}

.eyebrow {
  margin: 0 0 0.25rem;
  color: var(--color-muted, #64748b);
  font-size: 0.75rem;
  font-weight: 700;
  text-transform: uppercase;
}

.inventory-value__summary {
  display: flex;
  gap: 3rem;
  flex-wrap: wrap;
  padding: 1rem 0;
  border-block: 1px solid var(--border, #d7dedb);
}

.inventory-value__summary div {
  display: grid;
  gap: 0.25rem;
}

.inventory-value__summary strong {
  font-size: 1.15rem;
}

.segmented {
  display: inline-flex;
  border: 1px solid var(--border, #d7dedb);
  border-radius: 0.375rem;
  overflow: hidden;
}

.segmented__item {
  border: 0;
  padding: 0.45rem 0.75rem;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}

.segmented__item + .segmented__item {
  border-left: 1px solid var(--border, #d7dedb);
}

.segmented__item--active {
  background: rgba(15, 118, 110, 0.14);
  font-weight: 700;
}

.inventory-value__table {
  min-height: 12rem;
}

.numeric {
  text-align: right;
}

@media (max-width: 40rem) {
  .inventory-value__summary {
    gap: 1rem 2rem;
  }

  .inventory-value__header .toolbar {
    width: 100%;
  }
}
</style>