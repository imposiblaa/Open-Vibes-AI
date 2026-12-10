// A tiny hash router: #/set, #/bar/F3, #/strike/F3, #/modes/F3, #/files/F3

function parse() {
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean)
  return { view: parts[0] || 'set', note: parts[1] || null }
}

export const route = $state(parse())

window.addEventListener('hashchange', () => {
  const r = parse()
  route.view = r.view
  route.note = r.note
})

export function go(view: string, note?: string | null) {
  location.hash = note ? `#/${view}/${note}` : `#/${view}`
}
