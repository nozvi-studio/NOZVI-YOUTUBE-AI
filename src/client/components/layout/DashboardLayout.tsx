import React from "react";
import { Sidebar } from "./Sidebar.tsx";
import { GlobalMonitoringBar } from "./GlobalMonitoringBar.tsx";
import { ConfirmModal } from "../common/ConfirmModal.tsx";
import { useAuth } from "../../contexts/AuthContext.tsx";

interface DashboardLayoutProps {
  children: React.ReactNode;
}

export function DashboardLayout({ children }: DashboardLayoutProps) {
  const { isLogoutModalOpen, closeLogoutModal, logout } = useAuth();

  return (
    <div className="min-h-screen flex bg-canvas text-primary">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0 overflow-y-auto pb-16">
        {children}
      </div>

      <GlobalMonitoringBar />

      <ConfirmModal
        isOpen={isLogoutModalOpen}
        title="Xác nhận đăng xuất"
        description="Bạn có chắc chắn muốn đăng xuất khỏi NOZVI Studio không? Các dữ liệu đang xử lý dở dang sẽ được lưu trữ an toàn."
        confirmLabel="Đăng xuất"
        cancelLabel="Hủy bỏ"
        isDangerous={true}
        onConfirm={logout}
        onCancel={closeLogoutModal}
      />
    </div>
  );
}
