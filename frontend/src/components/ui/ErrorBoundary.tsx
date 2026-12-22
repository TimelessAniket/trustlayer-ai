import { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";

import { Button } from "./Button";

export interface ErrorBoundaryProps {
  children: ReactNode;
  resetKey?: string;
  title?: string;
  description?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo): void {
    // Error is intentionally captured without surfacing stack traces or secrets to the UI.
  }

  componentDidUpdate(prevProps: ErrorBoundaryProps): void {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  private handleReset = (): void => {
    this.setState({ hasError: false });
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="rounded-2xl border border-rose-500/40 bg-rose-950/30 p-8 text-center"
        >
          <p className="text-base font-semibold text-rose-100">
            {this.props.title ?? "Unable to render this view"}
          </p>
          <p className="mx-auto mt-2 max-w-md text-sm text-rose-200/80">
            {this.props.description ??
              "An unexpected rendering error occurred. You can retry this section or navigate elsewhere."}
          </p>
          <div className="mt-5 flex justify-center">
            <Button variant="secondary" size="sm" onClick={this.handleReset}>
              Try again
            </Button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
