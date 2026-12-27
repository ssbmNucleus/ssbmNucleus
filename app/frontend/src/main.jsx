import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import AppDialogHost from './shared/ui/AppDialogHost'
import './index.css'
import { install as installErrorRing } from './shared/lib/errorRing'

// Capture renderer errors from the very start so bug reports can carry them.
installErrorRing()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {/* Beside the app, not in it: a question asked on the loading screen (a link that started the
        app) has to stay when App switches to the main window. First, so App's effects can already ask. */}
    <AppDialogHost />
    <App />
  </StrictMode>,
)
