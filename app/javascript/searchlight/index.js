// Registers Searchlight's Stimulus controllers with the application's Stimulus instance.
import { application } from "controllers/application"
import { eagerLoadControllersFrom } from "@hotwired/stimulus-loading"

eagerLoadControllersFrom("searchlight/controllers", application)
