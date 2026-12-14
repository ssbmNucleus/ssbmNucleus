import { Component } from 'react'

/**
 * Keeps one part of the window from taking the rest down with it. React unmounts the whole tree when a render
 * throws and nothing above it catches: one damaged AI chat left the window an empty blue page (issue 110).
 *
 * Shows `fallback(error, reset)` instead of its children once they throw, and tries them again when `resetKey`
 * changes (another chat opened, the message updated) or `reset()` is called. `onError(error)` is told once per
 * failure, for a log line.
 */
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null, key: props.resetKey }
    this.reset = () => this.setState({ error: null })
  }

  static getDerivedStateFromError(error) {
    return { error: error || new Error('Something went wrong.') }
  }

  static getDerivedStateFromProps(props, state) {
    // Another subject: try rendering it, whatever the last one did.
    return Object.is(props.resetKey, state.key) ? null : { error: null, key: props.resetKey }
  }

  componentDidCatch(error) {
    this.props.onError?.(error)
    console.error('[ErrorBoundary]', this.props.name || '', error)
  }

  render() {
    if (this.state.error) return this.props.fallback ? this.props.fallback(this.state.error, this.reset) : null
    return this.props.children
  }
}
