import { AuthProvider, useAuth } from "./contexts/AuthContext.tsx";
import { TransVoiceUploadProvider } from "./contexts/TransVoiceUploadContext.tsx";
import { LoginView } from "./features/auth/components/LoginView.tsx";
import { DashboardLayout } from "./components/layout/DashboardLayout.tsx";
import { ChannelResearchWorkspace } from "./features/research/components/ChannelResearchWorkspace.tsx";
import { TransVoiceWorkspace } from "./features/transvoice/components/TransVoiceWorkspace.tsx";
import { SrtTranslateWorkspace } from "./features/srtTranslate/components/SrtTranslateWorkspace.tsx";
import { MarketsWorkspace } from "./features/markets/components/MarketsWorkspace.tsx";
import { SystemLogsWorkspace } from "./features/logs/components/SystemLogsWorkspace.tsx";
import { SettingsWorkspace } from "./features/settings/components/SettingsWorkspace.tsx";
import { ToastFeedback } from "./components/common/ToastFeedback.tsx";

function AppContent() {
  const { isAuthenticated, isLoading, activeWorkspace, toast, hideToast } =
    useAuth();

  if (isLoading) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center bg-canvas text-primary space-y-3">
        <div className="w-8 h-8 border-3 border-accent/20 border-t-accent rounded-full animate-spin" />
        <p className="text-xs font-semibold text-secondary">
          Đang khởi tạo NOZVI Studio...
        </p>
      </div>
    );
  }

  const renderWorkspace = () => {
    switch (activeWorkspace) {
      case "research":
        return <ChannelResearchWorkspace />;
      case "transvoice":
        return <TransVoiceWorkspace />;
      case "srt-translate":
        return <SrtTranslateWorkspace />;
      case "markets":
        return <MarketsWorkspace />;
      case "logs":
        return <SystemLogsWorkspace />;
      case "settings":
        return <SettingsWorkspace />;
    }
  };

  return (
    <>
      {!isAuthenticated ? (
        <LoginView />
      ) : (
        <DashboardLayout>{renderWorkspace()}</DashboardLayout>
      )}
      <ToastFeedback toast={toast} onClose={hideToast} />
    </>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <TransVoiceUploadProvider>
        <AppContent />
      </TransVoiceUploadProvider>
    </AuthProvider>
  );
}
