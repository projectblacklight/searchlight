// Fills in text from Searchlight's Rails locale files, which components pass to the controllers as
// data values.

// Replaces the %{name} placeholders of a translation.
export function interpolate(text, values) {
  return text.replace(/%\{(\w+)\}/g, (_placeholder, name) => values[name])
}

// Chooses among a translation's plural forms (zero, one, other, …) the way Rails does.
export function pluralize(forms, count) {
  const category = new Intl.PluralRules(document.documentElement.lang).select(count)
  const text = (count === 0 && forms.zero) || forms[category] || forms.other
  return interpolate(text, { count })
}
