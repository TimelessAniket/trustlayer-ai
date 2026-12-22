import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { CopyButton } from "../components/ui/CopyButton";
import { DataTable } from "../components/ui/DataTable";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { Input } from "../components/ui/Input";
import { JsonViewer } from "../components/ui/JsonViewer";
import { LoadingSpinner } from "../components/ui/LoadingSpinner";
import { Modal } from "../components/ui/Modal";
import { Pagination } from "../components/ui/Pagination";
import { Select } from "../components/ui/Select";
import { Skeleton } from "../components/ui/Skeleton";
import { StatusBadge } from "../components/ui/StatusBadge";
import { Tabs } from "../components/ui/Tabs";

describe("UI primitives", () => {
  it("renders Button states including loading and disabled", () => {
    const onClick = vi.fn();
    const { rerender } = render(<Button onClick={onClick}>Save</Button>);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onClick).toHaveBeenCalledTimes(1);

    rerender(
      <Button loading onClick={onClick}>
        Saving
      </Button>,
    );
    expect(screen.getByRole("button", { name: "Saving" })).toBeDisabled();
  });

  it("renders Badge and StatusBadge", () => {
    render(
      <div>
        <Badge variant="info">Custom</Badge>
        <StatusBadge status="completed" />
        <StatusBadge status="failed" />
        <StatusBadge status="owner" />
      </div>,
    );
    expect(screen.getByText("Custom")).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
    expect(screen.getByText("failed")).toBeInTheDocument();
    expect(screen.getByText("owner")).toBeInTheDocument();
  });

  it("renders DataTable loading, empty, and interactive row states", () => {
    const columns = [{ key: "name", header: "Name", render: (r: { id: string; name: string }) => r.name }];
    const onRowClick = vi.fn();

    const { rerender } = render(
      <DataTable columns={columns} rows={[]} rowKey={(r) => r.id} loading />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(/loading data/i);

    rerender(
      <DataTable
        columns={columns}
        rows={[]}
        rowKey={(r) => r.id}
        emptyTitle="No traces yet"
      />,
    );
    expect(screen.getByText("No traces yet")).toBeInTheDocument();

    rerender(
      <DataTable
        columns={columns}
        rows={[{ id: "1", name: "Trace One" }]}
        rowKey={(r) => r.id}
        onRowClick={onRowClick}
      />,
    );
    const cell = screen.getByText("Trace One");
    fireEvent.click(cell);
    expect(onRowClick).toHaveBeenCalledWith({ id: "1", name: "Trace One" });
    fireEvent.keyDown(cell.closest("tr")!, { key: "Enter" });
    expect(onRowClick).toHaveBeenCalledTimes(2);
  });

  it("handles Pagination boundaries and callbacks", () => {
    const onPageChange = vi.fn();
    const { rerender } = render(
      <Pagination total={25} limit={10} offset={0} onPageChange={onPageChange} />,
    );
    expect(screen.getByRole("button", { name: /previous/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /next/i }));
    expect(onPageChange).toHaveBeenCalledWith(10);

    rerender(<Pagination total={25} limit={10} offset={20} onPageChange={onPageChange} />);
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /previous/i }));
    expect(onPageChange).toHaveBeenCalledWith(10);
  });

  it("handles Modal open state and Escape key close", () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <Modal open={false} onClose={onClose} title="Hidden">
        <p>Body</p>
      </Modal>,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    rerender(
      <Modal open onClose={onClose} title="Create Item">
        <p>Modal content</p>
      </Modal>,
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("handles Tabs selection, Input, Select, EmptyState, ErrorBanner, Spinner, Skeleton", () => {
    const onTab = vi.fn();
    const onRetry = vi.fn();
    render(
      <div>
        <Tabs
          items={[
            { id: "a", label: "Overview", count: 2 },
            { id: "b", label: "Results" },
          ]}
          activeId="a"
          onChange={onTab}
        />
        <Input label="Agent name" error="Required" />
        <Select
          label="Framework"
          options={[
            { value: "custom", label: "Custom" },
            { value: "langgraph", label: "LangGraph" },
          ]}
          defaultValue="custom"
        />
        <EmptyState title="Empty" description="Nothing here" />
        <ErrorBanner message="Request failed" onRetry={onRetry} />
        <LoadingSpinner label="Fetching..." />
        <Skeleton className="h-4 w-24" />
      </div>,
    );

    fireEvent.click(screen.getByRole("tab", { name: /results/i }));
    expect(onTab).toHaveBeenCalledWith("b");
    expect(screen.getByLabelText("Agent name")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Framework")).toHaveValue("custom");
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Fetching...")).toBeInTheDocument();
  });

  it("renders JsonViewer for data and null states plus CopyButton", () => {
    render(
      <div>
        <JsonViewer title="Input" data={{ hello: "world" }} />
        <JsonViewer title="Output" data={null} />
        <CopyButton value="abc" label="Copy ID" />
      </div>,
    );
    expect(screen.getByText(/"hello": "world"/)).toBeInTheDocument();
    expect(screen.getByText("Not captured")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /copy id/i })).toBeInTheDocument();
  });
});
