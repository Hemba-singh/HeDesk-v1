import React from "react";

// Catches render-time crashes in the routed app so one bad page shows a
// recoverable message instead of a blank screen. "Try again" re-renders
// the children (useful after a transient data hiccup); "Reload page" is
// the hard reset. Toasts live outside this boundary in App.js, so they
// keep working even while the fallback is shown.
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error, info) {
    console.error("ErrorBoundary caught an error:", error, info);
  }

  handleRetry = () => {
    this.setState({ hasError: false });
  };

  handleReload = () => {
    window.location.reload();
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }
    return (
      <div
        className="flex items-center justify-center min-h-[60vh] p-6"
        data-testid="error-boundary-fallback"
      >
        <div className="max-w-md w-full text-center space-y-4 rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
          <h1
            className="text-xl font-bold text-slate-900"
            style={{ fontFamily: "Manrope" }}
          >
            Something went wrong
          </h1>
          <p className="text-sm text-slate-500">
            This page ran into an unexpected error. Your data is safe — try
            again, or reload the page if it keeps happening.
          </p>
          <div className="flex items-center justify-center gap-3">
            <button
              type="button"
              onClick={this.handleRetry}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium"
              data-testid="error-boundary-retry-btn"
            >
              Try again
            </button>
            <button
              type="button"
              onClick={this.handleReload}
              className="px-4 py-2 rounded-lg border border-slate-300 hover:bg-slate-50 text-slate-700 text-sm font-medium"
              data-testid="error-boundary-reload-btn"
            >
              Reload page
            </button>
          </div>
        </div>
      </div>
    );
  }
}
