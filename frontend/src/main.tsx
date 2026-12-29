import React from 'react'
import ReactDOM from 'react-dom/client'
import { App } from './App'
import { bootstrapApiAccessToken } from './services/api'
import './index.css'

const container = document.getElementById('root')
if (!container) throw new Error('Root element not found')

const root = ReactDOM.createRoot(container)

// Recupere le jeton de session locale (boucle locale) avant le premier rendu :
// le WebSocket et les appels API demarrent ainsi sans demander de cle API.
void bootstrapApiAccessToken().finally(() => {
  root.render(
    <React.StrictMode>
      <App />
    </React.StrictMode>
  )
})
