import React from "react";

/**
 * React Error Boundary preventing a single rendering error from crashing the whole UI.
 */
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || "Unexpected rendering error." };
  }

  componentDidCatch(error) {
    if (import.meta.env.DEV) {
      // eslint-disable-next-line no-console
      console.error("SafeRoute ErrorBoundary caught:", error);
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            minHeight: "100vh",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 24,
            background: "#EAF4F3",
            color: "#142B3D",
            fontFamily: "system-ui, sans-serif",
          }}
        >
          <div
            style={{
              maxWidth: 440,
              background: "#FFFFFF",
              border: "1px solid #C7D6D9",
              borderRadius: 12,
              padding: 24,
              textAlign: "center",
            }}
          >
            <h1 style={{ margin: "0 0 8px", fontSize: 22 }}>Something went wrong</h1>
            <p style={{ margin: "0 0 16px", fontSize: 14, color: "#536575" }}>
              {this.state.message}
            </p>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => window.location.reload()}
            >
              Reload SafeRoute AI
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
