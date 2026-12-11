const byId = id => document.getElementById(id)
const filters = byId('filters')
const edit = byId('edit')
const dialog = byId('details')
const fieldNames = {
  serial_number: 'Serial number', device_type: 'Device type', manufacturer: 'Manufacturer',
  model: 'Model', status: 'Status', assigned_to: 'Assigned to', country: 'Country',
  purchase_date: 'Purchase date', warranty_end: 'Warranty end', cost: 'Cost',
}
let page = 1
let activeDevice
let currentRequest = 0

function element(tag, text, className) {
  const node = document.createElement(tag)
  if (text !== undefined) node.textContent = text
  if (className) node.className = className
  return node
}

function notice(text, error = false, target = 'notice') {
  byId(target).textContent = text
  byId(target).classList.toggle('error', error)
}

async function api(path, method = 'GET', data) {
  const options = { method }
  if (data) {
    options.headers = { 'Content-Type': 'application/json' }
    options.body = JSON.stringify(data)
  }
  const response = await fetch('/api' + path, options)
  const body = await response.json()
  if (!response.ok) {
    const detail = Array.isArray(body.detail)
      ? body.detail.map(item => `${item.loc.at(-1)}: ${item.msg}`).join('. ')
      : body.detail
    throw new Error(detail || 'The request failed.')
  }
  return body
}

async function summary() {
  const payload = await api('/summary')
  const cards = [{ label: 'Total devices', count: payload.total }, ...payload.status.slice(0, 4)]
  byId('summary').replaceChildren(...cards.map(({ label, count }) => {
    const card = element('div', label, 'card')
    card.append(element('strong', count))
    return card
  }))
  for (const name of ['country', 'status', 'device_type']) {
    const select = filters.elements.namedItem(name)
    const selected = select.value
    const labels = payload[name].map(({ label }) => label).sort((a, b) => a.localeCompare(b))
    select.replaceChildren(new Option('All', ''), ...labels.map(label => new Option(label, label)))
    select.value = labels.includes(selected) ? selected : ''
  }
}

async function inventory() {
  const request = ++currentRequest
  const params = new URLSearchParams(new FormData(filters))
  params.set('page', page)
  const rows = byId('devices')
  const messageRow = message => {
    const row = element('tr')
    const cell = element('td', message)
    cell.colSpan = 6
    row.append(cell)
    rows.replaceChildren(row)
  }
  messageRow('Loading devices…')
  byId('previous').disabled = byId('next').disabled = true
  byId('page-label').textContent = ''
  try {
    const response = await api('/devices?' + params)
    if (request !== currentRequest) return
    const { items, total, page_size: size } = response
    if (!items.length && page > 1) {
      page = Math.max(1, Math.ceil(total / size))
      return inventory()
    }
    rows.replaceChildren(...items.map(device => {
      const row = element('tr')
      const tag = element('td')
      const open = element('button', device.asset_tag, 'link')
      open.addEventListener('click', () => details(device.asset_tag))
      tag.append(open)
      row.append(tag, ...[
        `${device.manufacturer} ${device.model}`, device.device_type,
        device.status, device.country, device.assigned_to || '—',
      ].map(value => element('td', value)))
      return row
    }))
    if (!total) messageRow('No devices match these filters.')
    byId('page-label').textContent = total ? `${(page - 1) * size + 1}–${Math.min(page * size, total)} of ${total}` : '0 devices'
    byId('previous').disabled = page <= 1
    byId('next').disabled = page * size >= total
  } catch (error) {
    if (request === currentRequest) messageRow(error.message)
  }
}

async function details(tag) {
  byId('device-title').textContent = tag
  notice('Loading device…', false, 'detail-message')
  edit.hidden = true
  dialog.showModal()
  try {
    activeDevice = await api('/devices/' + encodeURIComponent(tag))
    byId('fields').replaceChildren(...Object.entries(fieldNames).map(([name, text]) => {
      const label = element('label', text)
      const input = element('input')
      input.name = name
      if (name.endsWith('_date') || name === 'warranty_end') input.type = 'date'
      if (name === 'cost') {
        input.type = 'number'
        input.step = 'any'
        input.min = '0'
      }
      input.required = ['device_type', 'manufacturer', 'model', 'status', 'country'].includes(name)
      input.maxLength = 160
      input.value = activeDevice[name] ?? ''
      label.append(input)
      return label
    }))
    edit.hidden = false
    notice('', false, 'detail-message')
  } catch (error) {
    notice(error.message, true, 'detail-message')
  }
}

edit.addEventListener('submit', async event => {
  event.preventDefault()
  const changes = { revision: activeDevice.revision }
  for (const [key, raw] of new FormData(edit)) {
    const value = raw.trim() ? (key === 'cost' ? Number(raw) : raw.trim()) : null
    if (value !== activeDevice[key]) changes[key] = value
  }
  if (Object.keys(changes).length === 1) return notice('No changes to save.', false, 'detail-message')
  const submit = edit.querySelector('button')
  submit.disabled = true
  try {
    await api('/devices/' + encodeURIComponent(activeDevice.asset_tag), 'PATCH', changes)
    dialog.close()
    notice('Device saved.')
    if (byId('quality').hidden) {
      await summary()
      await inventory()
    } else {
      await quality()
    }
  } catch (error) {
    notice(error.message, true, dialog.open ? 'detail-message' : 'notice')
  } finally {
    submit.disabled = false
  }
})

byId('close').addEventListener('click', () => dialog.close())
filters.addEventListener('submit', event => {
  event.preventDefault()
  page = 1
  inventory()
})
filters.addEventListener('change', event => {
  if (event.target.tagName === 'SELECT') {
    page = 1
    inventory()
  }
})
byId('next').addEventListener('click', () => { page++; inventory() })
byId('previous').addEventListener('click', () => { page--; inventory() })

async function quality() {
  const container = byId('issues')
  container.replaceChildren(element('p', 'Checking device records…'))
  try {
    const items = await api('/quality/issues')
    if (!items.length) return container.replaceChildren(element('p', 'No data-quality issues found.'))
    container.replaceChildren(...items.map(item => {
      const card = element('article', undefined, 'issue')
      const tag = element('button', item.asset_tag, 'link')
      tag.addEventListener('click', () => details(item.asset_tag))
      const labels = { variant: 'Inconsistent label', missing: 'Missing', duplicate: 'Duplicate', before_purchase: 'Before purchase' }
      card.append(tag, element('p', `${fieldNames[item.field]} · ${labels[item.issue]}`),
        element('p', `Current value: ${item.current_value || 'Empty'}`))
      const act = (label, path, payload, message, primary = false) => {
        const button = element('button', label, primary ? 'primary' : '')
        button.addEventListener('click', async () => {
          const buttons = [...card.querySelectorAll('button')]
          buttons.forEach(control => { control.disabled = true })
          try {
            await api(path, 'POST', payload)
            notice(message)
            await quality()
          } catch (error) {
            notice(error.message, true)
            buttons.forEach(control => { control.disabled = false })
          }
        })
        card.append(button)
      }
      if (item.note) card.append(element('p', item.note))
      if (item.can_suggest && !item.suggestion) {
        act('Suggest a fix', `/quality/${encodeURIComponent(item.asset_tag)}/${item.field}/suggest`, null, 'Suggestion ready for review.')
      }
      if (item.suggestion) {
        const suggestion = item.suggestion
        card.append(element('p', `Proposed value: ${suggestion.proposed_value}`), element('p', suggestion.reason),
          element('p', `${Math.round(suggestion.confidence * 100)}% confidence · ${suggestion.source === 'mock' ? 'Mock mode' : 'Live model'}`))
        if (suggestion.state === 'pending') {
          const path = `/quality/suggestions/${suggestion.id}/decision`
          act('Approve', path, { action: 'approve' }, 'Correction approved and saved.', true)
          act('Reject', path, { action: 'reject' }, 'Suggestion rejected.')
        } else {
          card.append(element('p', 'Suggestion rejected.'))
        }
      }
      return card
    }))
  } catch (error) {
    container.replaceChildren(element('p', error.message, 'error'))
    const retry = element('button', 'Retry')
    retry.addEventListener('click', quality)
    container.append(retry)
  }
}

async function showInventory() {
  try {
    await summary()
  } catch (error) {
    notice(error.message, true)
  }
  await inventory()
}

function showTab(type) {
  const isInventory = type === 'inventory'
  byId('inventory').hidden = !isInventory
  byId('quality').hidden = isInventory
  byId('inventory-tab').setAttribute('aria-pressed', isInventory)
  byId('quality-tab').setAttribute('aria-pressed', !isInventory)
  notice('')
  if (isInventory) showInventory()
  else quality()
}

byId('inventory-tab').addEventListener('click', () => showTab('inventory'))
byId('quality-tab').addEventListener('click', () => showTab('quality'))
showInventory()
