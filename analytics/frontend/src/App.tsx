import { Navigate, Route, Routes } from "react-router-dom";
import WorkspacesPage from "./pages/WorkspacesPage";
import WorkspaceLayout from "./pages/WorkspaceLayout";
import OverviewPage from "./pages/OverviewPage";
import DataPage from "./pages/DataPage";
import DatasetPage from "./pages/DatasetPage";
import ImportPage from "./pages/ImportPage";
import ModelPage from "./pages/ModelPage";
import SqlPage from "./pages/SqlPage";
import SemanticPage from "./pages/SemanticPage";
import ReportsPage from "./pages/ReportsPage";
import ReportEditor from "./pages/ReportEditor";
import DashboardsPage from "./pages/DashboardsPage";
import DashboardView from "./pages/DashboardView";
import AskPage from "./pages/AskPage";
import LineagePage from "./pages/LineagePage";
import HistoryPage from "./pages/HistoryPage";
import MemoryPage from "./pages/MemoryPage";
import AlertsPage from "./pages/AlertsPage";
import ReorderPage from "./pages/ReorderPage";
import ReorderSkuPage from "./pages/ReorderSkuPage";
import HelpPage from "./pages/HelpPage";
import DataIssuesPage from "./pages/DataIssuesPage";
import SettingsPage from "./pages/SettingsPage";
import AdminPage from "./pages/AdminPage";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<WorkspacesPage />} />
      <Route path="/admin" element={<AdminPage />} />
      <Route path="/w/:wsId" element={<WorkspaceLayout />}>
        <Route index element={<OverviewPage />} />
        <Route path="data" element={<DataPage />} />
        <Route path="data/:dsId" element={<DatasetPage />} />
        <Route path="import" element={<ImportPage />} />
        <Route path="model" element={<ModelPage />} />
        <Route path="sql" element={<SqlPage />} />
        <Route path="semantic" element={<SemanticPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="reports/:reportId" element={<ReportEditor />} />
        <Route path="dashboards" element={<DashboardsPage />} />
        <Route path="reorder" element={<ReorderPage />} />
        <Route path="reorder/sku/:sku" element={<ReorderSkuPage />} />
        <Route path="dashboards/:dashId" element={<DashboardView />} />
        <Route path="ask" element={<AskPage />} />
        <Route path="ask/:convId" element={<AskPage />} />
        <Route path="lineage" element={<LineagePage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="memory" element={<MemoryPage />} />
        <Route path="data-issues" element={<DataIssuesPage />} />
        <Route path="alerts" element={<AlertsPage />} />
        <Route path="help" element={<HelpPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" />} />
    </Routes>
  );
}
