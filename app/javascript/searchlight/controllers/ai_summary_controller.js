import { Controller } from "@hotwired/stimulus"
import DOMPurify from "dompurify"
import { marked } from "marked"

// Deliberately narrower than the chat controller's allowlist: the summary has no verified sources
// to validate hrefs against, so links are unwrapped to text rather than rendered.
const summaryTags = ["p", "br", "strong", "em", "del", "code", "ul", "ol", "li"]

export default class extends Controller {
  static targets = ["content", "skeleton", "status", "toggle"]
  static values = {
    url: String, token: String, loading: String, loaded: String, unavailable: String, showMore: String, showLess: String
  }

  connect() {
    this.observer = new ResizeObserver(() => this.updateToggle())
    this.observer.observe(this.contentTarget)
    if (this.contentTarget.textContent) {
      this.endPlaceholder()
      return
    }
    this.load()
  }

  disconnect() {
    this.request?.abort()
    this.observer.disconnect()
  }

  async load() {
    this.request?.abort()
    const request = new AbortController()
    this.request = request
    this.statusTarget.textContent = this.loadingValue
    this.startPlaceholder()
    try {
      const response = await fetch(this.urlValue, {
        method: "POST",
        signal: request.signal,
        headers: {
          "Content-Type": "application/json",
          "Accept": "application/json",
          "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')?.content || ""
        },
        body: JSON.stringify({ token: this.tokenValue })
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || this.unavailableValue)
      this.renderSummary(data.summary)
      this.endPlaceholder()
      this.contentTarget.hidden = false
      this.statusTarget.textContent = this.loadedValue
      this.statusTarget.classList.add("visually-hidden")
      this.updateToggle()
    } catch (error) {
      if (request.signal.aborted) return
      this.endPlaceholder()
      this.statusTarget.textContent = error.message
    }
  }

  // Invisible rather than hidden keeps the toggle's row for the caption to sit in. The caption
  // stays through an error; only a loaded summary hides it.
  startPlaceholder() {
    this.loading = true
    this.statusTarget.classList.remove("visually-hidden")
    this.skeletonTarget.hidden = false
    this.toggleTarget.hidden = false
    this.toggleTarget.classList.add("invisible")
  }

  endPlaceholder() {
    this.loading = false
    this.skeletonTarget.hidden = true
    this.toggleTarget.hidden = true
    this.toggleTarget.classList.remove("invisible")
  }

  renderSummary(text) {
    const html = marked.parse(text, { breaks: true, gfm: true })
    const sanitizedHtml = DOMPurify.sanitize(html, { ALLOWED_TAGS: summaryTags, ALLOWED_ATTR: [] })
    const template = document.createElement("template")
    template.innerHTML = sanitizedHtml
    this.contentTarget.replaceChildren(template.content)
  }

  updateToggle() {
    if (this.loading) return

    const expanded = this.toggleTarget.getAttribute("aria-expanded") === "true"
    this.toggleTarget.hidden = !expanded && this.contentTarget.scrollHeight <= this.contentTarget.clientHeight + 1
  }

  toggle() {
    const expanded = this.toggleTarget.getAttribute("aria-expanded") !== "true"
    this.toggleTarget.setAttribute("aria-expanded", String(expanded))
    this.toggleTarget.textContent = expanded ? this.showLessValue : this.showMoreValue
    this.contentTarget.classList.toggle("is-expanded", expanded)
    this.updateToggle()
  }

  dismiss() {
    this.element.remove()
  }
}
