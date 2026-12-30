import React from "react";
import type { UserProfile } from "../types/api.ts";
import {
  authService,
  type AuthTokenSession,
  type LoginCredentials,
} from "../services/authService.ts";
import { profileApi } from "../services/profileApi.ts";
import { reportActivity, startActivityReports } from "../services/activityApi.ts";
import {
  AuthSessionController,
  deriveIsProfileVerified,
} from "../services/authLifecycle.ts";
import {
  buildRoutePath,
  parseAppRoute,
  type PipelineStepId,
  type WorkspaceView,
} from "../utils/router.ts";

export type { WorkspaceView, PipelineStepId };

export interface ToastState {
  id: string;
  message: string;
  type: "success" | "error" | "info";
}

interface AuthContextValue {
  session: AuthTokenSession | null;
  profile: UserProfile | null;
  accessToken: string | null;
  isLoading: boolean;
  isProfileLoading: boolean;
  isAuthenticated: boolean;
  isProfileVerified: boolean;
  activeWorkspace: WorkspaceView;
  activePipelineStep: PipelineStepId;
  setActiveWorkspace: (view: WorkspaceView, step?: PipelineStepId) => void;
  setActivePipelineStep: (step: PipelineStepId) => void;
  login: (credentials: LoginCredentials) => Promise<void>;
  logout: () => Promise<void>;
  getAccessToken: () => Promise<string | null>;
  handleAuthError: (status: number, detail?: string) => Promise<void>;
  isLogoutModalOpen: boolean;
  openLogoutModal: () => void;
  closeLogoutModal: () => void;
  authNotice: string | null;
  clearAuthNotice: () => void;
  toast: ToastState | null;
  showToast: (message: string, type?: "success" | "error" | "info") => void;
  hideToast: () => void;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

function resolveInitialRoute() {
  if (typeof window === "undefined") {
    return { workspace: "transvoice" as WorkspaceView, pipelineStep: 1 as PipelineStepId };
  }
  return parseAppRoute(window.location.pathname, window.location.search);
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSessionState] = React.useState<AuthTokenSession | null>(null);
  const [profile, setProfile] = React.useState<UserProfile | null>(null);
  const [isLoading, setIsLoading] = React.useState(true);
  const [isProfileLoading, setIsProfileLoading] = React.useState(false);
  const [routeState, setRouteState] = React.useState(resolveInitialRoute);
  const activeWorkspace = routeState.workspace;
  const activePipelineStep = routeState.pipelineStep;

  const navigateToRoute = React.useCallback(
    (workspace: WorkspaceView, pipelineStep: PipelineStepId) => {
      setRouteState({ workspace, pipelineStep });
      if (typeof window !== "undefined") {
        const targetPath = buildRoutePath(workspace, pipelineStep);
        if (window.location.pathname !== targetPath) {
          window.history.pushState({ workspace, pipelineStep }, "", targetPath);
        }
      }
    },
    []
  );

  const setActiveWorkspace = React.useCallback(
    (view: WorkspaceView, step?: PipelineStepId) => {
      const nextStep =
        view === "transvoice" ? (step ?? routeState.pipelineStep ?? 1) : 1;
      navigateToRoute(view, nextStep);
    },
    [navigateToRoute, routeState.pipelineStep]
  );

  const setActivePipelineStep = React.useCallback(
    (step: PipelineStepId) => {
      navigateToRoute("transvoice", step);
    },
    [navigateToRoute]
  );

  React.useEffect(() => {
    if (typeof window === "undefined") return;
    const handlePopState = () => {
      setRouteState(parseAppRoute(window.location.pathname, window.location.search));
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);
  const [isLogoutModalOpen, setIsLogoutModalOpen] = React.useState(false);
  const [authNotice, setAuthNotice] = React.useState<string | null>(null);
  const [toast, setToast] = React.useState<ToastState | null>(null);

  const toastTimerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  const mountedRef = React.useRef(true);
  const sessionRef = React.useRef<AuthTokenSession | null>(session);
  sessionRef.current = session;

  const updateSession = React.useCallback(
    (nextSession: AuthTokenSession | null) => {
      sessionRef.current = nextSession;
      setSessionState(nextSession);
    },
    []
  );

  const hideToast = React.useCallback(() => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
      toastTimerRef.current = null;
    }
    setToast(null);
  }, []);

  const showToast = React.useCallback(
    (message: string, type: "success" | "error" | "info" = "info") => {
      if (toastTimerRef.current) {
        clearTimeout(toastTimerRef.current);
      }
      setToast({
        id: `toast-${Date.now()}`,
        message,
        type,
      });
      toastTimerRef.current = setTimeout(() => {
        setToast(null);
        toastTimerRef.current = null;
      }, 4500);
    },
    []
  );

  const clearAuthNotice = React.useCallback(() => {
    setAuthNotice(null);
  }, []);

  const controllerRef = React.useRef<AuthSessionController | null>(null);
  if (controllerRef.current === null) {
    controllerRef.current = new AuthSessionController(authService, profileApi, {
      isMounted: () => mountedRef.current,
      getSession: () => sessionRef.current,
      setSession: updateSession,
      setProfile,
      setIsProfileLoading,
      setAuthNotice,
      showToast,
      reportActivity: (event, accessToken) => void reportActivity(event, accessToken),
    });
  }

  React.useEffect(() => {
    mountedRef.current = true;
    const controller = controllerRef.current!;

    const unsubscribe = authService.onAuthStateChange((event, nextSession) => {
      controller.handleAuthStateChange(event, nextSession);
    });

    authService
      .getCurrentSession()
      .then(async (initialSession) => {
        if (!mountedRef.current) return;
        updateSession(initialSession);
        setIsLoading(false);
        if (initialSession) {
          await controller.hydrateInitialSession(initialSession);
        }
      })
      .catch(() => {
        if (mountedRef.current) {
          setIsLoading(false);
        }
      });

    return () => {
      mountedRef.current = false;
      controller.clearDeferredTimers();
      unsubscribe();
      if (toastTimerRef.current) {
        clearTimeout(toastTimerRef.current);
      }
    };
  }, [updateSession]);

  const login = React.useCallback(async (credentials: LoginCredentials) => {
    await controllerRef.current!.login(credentials);
  }, []);

  const logout = React.useCallback(async () => {
    setIsLogoutModalOpen(false);
    await controllerRef.current!.logout();
  }, []);

  const getAccessToken = React.useCallback(async () => {
    return controllerRef.current!.getAccessToken();
  }, []);

  const handleAuthError = React.useCallback(
    async (status: number, detail?: string) => {
      await controllerRef.current!.handleAuthError(status, detail);
    },
    []
  );

  const openLogoutModal = React.useCallback(() => {
    setIsLogoutModalOpen(true);
  }, []);

  const closeLogoutModal = React.useCallback(() => {
    setIsLogoutModalOpen(false);
  }, []);

  const isProfileVerified = deriveIsProfileVerified(session, profile);

  const activeUserId = isProfileVerified ? profile?.id : undefined;
  React.useEffect(() => {
    if (!activeUserId) return;
    return startActivityReports(() => {
      void getAccessToken()
        .then((token) => (token ? reportActivity("active", token) : undefined))
        .catch(() => undefined);
    });
  }, [activeUserId, getAccessToken]);

  const value = React.useMemo<AuthContextValue>(
    () => ({
      session,
      profile,
      accessToken: session?.accessToken ?? null,
      isLoading,
      isProfileLoading,
      isAuthenticated: Boolean(session),
      isProfileVerified,
      activeWorkspace,
      activePipelineStep,
      setActiveWorkspace,
      setActivePipelineStep,
      login,
      logout,
      getAccessToken,
      handleAuthError,
      isLogoutModalOpen,
      openLogoutModal,
      closeLogoutModal,
      authNotice,
      clearAuthNotice,
      toast,
      showToast,
      hideToast,
    }),
    [
      session,
      profile,
      isLoading,
      isProfileLoading,
      isProfileVerified,
      activeWorkspace,
      activePipelineStep,
      setActiveWorkspace,
      setActivePipelineStep,
      login,
      logout,
      getAccessToken,
      handleAuthError,
      isLogoutModalOpen,
      openLogoutModal,
      closeLogoutModal,
      authNotice,
      clearAuthNotice,
      toast,
      showToast,
      hideToast,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
