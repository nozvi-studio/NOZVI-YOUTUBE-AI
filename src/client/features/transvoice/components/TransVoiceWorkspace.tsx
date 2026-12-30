import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth, type PipelineStepId } from "../../../contexts/AuthContext.tsx";
import {
  useTransVoiceActions,
  useTransVoiceState,
} from "../../../contexts/TransVoiceUploadContext.tsx";
import { RenderPreviewModal } from "./RenderPreviewModal.tsx";
import { RenderQueueTable } from "./RenderQueueTable.tsx";
import { NarrationPanel } from "./NarrationPanel.tsx";
import { TtsQueueTable } from "./TtsQueueTable.tsx";
import { DriveConnectionBar } from "../../../components/common/DriveConnectionBar.tsx";
import { BatchIntakePanel } from "./BatchIntakePanel.tsx";
import { BatchQueueTable } from "./BatchQueueTable.tsx";
import { SrtCompareModal } from "./SrtCompareModal.tsx";
import { TranslateQueueTable } from "./TranslateQueueTable.tsx";
import { useTransVoiceWorkspaceData } from "../hooks/useTransVoiceWorkspaceData.ts";
import { useNarrationRenderState } from "../hooks/useNarrationRenderState.ts";
import { useTransVoiceLiveSync } from "../hooks/useTransVoiceLiveSync.ts";
import { useStagedItemActions } from "../hooks/useStagedItemActions.ts";
import { useTaskPipelineActions } from "../hooks/useTaskPipelineActions.ts";
import { PipelineStepper } from "./transVoiceWorkspace/PipelineStepper.tsx";
import { SrtSourceModeBar } from "./transVoiceWorkspace/SrtSourceModeBar.tsx";
import { TtsProviderBar } from "./transVoiceWorkspace/TtsProviderBar.tsx";
import { FilmCharactersModal } from "./FilmCharactersModal.tsx";
import type { FilmControls } from "./FilmPicker.tsx";
import { filmApi } from "../../../services/filmApi.ts";
import type { Film } from "../../../types/transvoice.ts";
import { TranslationCostPanel } from "./TranslationCostPanel.tsx";

export function TransVoiceWorkspace() {
  const {
    getAccessToken,
    isProfileVerified,
    activePipelineStep: activeStep,
    setActivePipelineStep: setActiveStep,
    setActiveWorkspace,
  } = useAuth();
  const {
    localNotice,
    setLocalNotice,
    stagedItems,
    setStagedItems,
    activeMarkets,
    marketConfig,
    selectedMarketId,
    translatingTaskIds,
    setTranslatingTaskIds,
    generatingTtsKeys,
    setGeneratingTtsKeys,
    compareTaskId,
    setCompareTaskId,
    compareMarketCode,
    setCompareMarketCode,
    compareData,
    setCompareData,
    isLoadingCompare,
    setIsLoadingCompare,
    compareError,
    setCompareError,
  } = useTransVoiceWorkspaceData({
    activeStep,
    getAccessToken,
    isProfileVerified,
  });

  const {
    narrationStates,
    setNarrationStates,
    selectedTtsVideo,
    setSelectedTtsVideo,
    renderJobs,
    setRenderJobs,
    startingRenderKeys,
    previewRenderTarget,
    setPreviewRenderTarget,
    refreshRenderJobs,
    handleStartRender,
    handleStartRenderAllForTask,
    handleDownloadRenderedVideo,
    refreshNarrationStates,
    handleGenerateTtsFromList,
    hasPendingNarration,
  } = useNarrationRenderState({
    activeStep,
    getAccessToken,
    activeMarkets,
    setLocalNotice,
    setGeneratingTtsKeys,
  });

  const {
    driveStatus,
    isDriveLoading,
    isSubmitting,
    isSseConnected,
    batches,
    pendingTaskIds,
    notice: contextNotice,
  } = useTransVoiceState();

  const {
    clearNotice,
    connectDrive,
    disconnectDrive,
    pickDriveVideos,
    scanDriveLink,
    submitDriveBatch,
    submitLocalUploadBatch,
    cancelTask,
    retryTask,
    updateTask,
    translateTask,
    deleteTask,
    retryFailedBatch,
    subscribeNarrationUpdates,
    subscribeRenderUpdates,
    refreshState,
  } = useTransVoiceActions();

  const { handleScanLocalData } = useTransVoiceLiveSync({
    activeStep,
    getAccessToken,
    setLocalNotice,
    refreshState,
    subscribeNarrationUpdates,
    subscribeRenderUpdates,
    setNarrationStates,
    setRenderJobs,
    hasPendingNarration,
    selectedTtsVideo,
    isSseConnected,
    refreshNarrationStates,
  });

  const isDriveConnected =
    driveStatus.connected && driveStatus.status !== "revoked";
  const displayedNotice = localNotice || contextNotice || "";

  const handleStepClick = (stepId: PipelineStepId) => {
    setActiveStep(stepId);
    setLocalNotice("");
    clearNotice();
  };

  const [films, setFilms] = useState<Film[]>([]);
  const [openTable, setOpenTable] = useState<{
    filmId: string;
    marketIds: string[];
    marketId: string;
  } | null>(null);

  const keepFilm = useCallback(
    (film: Film) =>
      setFilms((prev) =>
        [...prev.filter((item) => item.id !== film.id), film].sort((a, b) =>
          a.name.localeCompare(b.name, "vi")
        )
      ),
    []
  );

  useEffect(() => {
    if (!isProfileVerified) return;
    let isCurrent = true;
    void (async () => {
      try {
        const token = await getAccessToken();
        const loaded = token ? await filmApi.list(token) : [];
        if (isCurrent) setFilms(loaded);
      } catch (err) {
        if (isCurrent) setLocalNotice((err as Error).message);
      }
    })();
    return () => {
      isCurrent = false;
    };
  }, [getAccessToken, isProfileVerified, setLocalNotice]);

  const filmControls = useMemo<FilmControls>(
    () => ({
      films,
      onCreate: async (name) => {
        try {
          const token = await getAccessToken();
          if (!token) return null;
          const film = await filmApi.create(token, name);
          keepFilm(film);
          return film;
        } catch (err) {
          setLocalNotice((err as Error).message);
          return null;
        }
      },
      onOpenCharacters: (filmId, marketIds, marketId = marketIds[0]) =>
        setOpenTable({ filmId, marketIds, marketId }),
    }),
    [films, getAccessToken, keepFilm, setLocalNotice]
  );
  const openFilm = films.find((film) => film.id === openTable?.filmId);

  const [compareInitialTab, setCompareInitialTab] = useState<
    "subtitles" | "ocr"
  >("subtitles");

  const {
    handleStageItems,
    handleRenameStagedItem,
    handleRemoveStagedItem,
    handleUpdateStagedSteps,
    handleUpdateStagedMarkets,
    handleBulkApplyStagedSteps,
    handleUpdateStagedFilm,
    handleUpdateStagedOcrBand,
    handleBulkApplyStagedOcrBand,
    submitStagedSubset,
  } = useStagedItemActions({
    setStagedItems,
    setLocalNotice,
    isDriveConnected,
    submitDriveBatch,
    submitLocalUploadBatch,
  });

  const {
    handleRetryAllFailed,
    handleDownloadTaskSrt,
    compareViewMode,
    setCompareViewMode,
    loadSrtCompare,
    handleOpenSrtCompare,
    handleChangeCompareViewMode,
    handleTranslateTask,
    handleCancelTranslate,
    handleCancelTts,
    handleCancelRender,
    handleDownloadTranslatedSrt,
    activeCompareTask,
  } = useTaskPipelineActions({
    getAccessToken,
    batches,
    activeMarkets,
    selectedMarketId,
    setLocalNotice,
    setTranslatingTaskIds,
    compareTaskId,
    compareMarketCode,
    setCompareTaskId,
    setCompareMarketCode,
    compareData,
    setCompareData,
    setIsLoadingCompare,
    setCompareError,
    retryFailedBatch,
    translateTask,
    refreshNarrationStates,
    refreshRenderJobs,
  });

  return (
    <div className="flex-1 flex flex-col bg-canvas text-primary px-4 sm:px-5 py-4 space-y-4 w-full">
      {/* Workspace Header & 4-Step Linear Pipeline Stepper */}
      <PipelineStepper activeStep={activeStep} onStepClick={handleStepClick} />

      {displayedNotice && (
        <div
          role="status"
          className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs sm:text-sm font-medium flex items-center justify-between gap-3"
        >
          <span>{displayedNotice}</span>
          <button
            type="button"
            onClick={() => {
              setLocalNotice("");
              clearNotice();
            }}
            className="text-xs font-semibold text-amber-900 hover:underline shrink-0"
          >
            Đóng
          </button>
        </div>
      )}

      {activeStep === 1 ? (
        <div className="space-y-4">
          <SrtSourceModeBar />

          <DriveConnectionBar
            driveStatus={driveStatus}
            isLoading={isDriveLoading}
            onConnect={() => {
              setLocalNotice("");
              void connectDrive();
            }}
            onDisconnect={() => {
              setLocalNotice("");
              void disconnectDrive();
            }}
          />

          <BatchIntakePanel
            isDriveConnected={isDriveConnected}
            hasDriveReadScope={Boolean(driveStatus.hasReadScope)}
            onConnectDrive={() => {
              setLocalNotice("");
              void connectDrive();
            }}
            onPickDriveVideos={pickDriveVideos}
            onScanDriveLink={scanDriveLink}
            onStageItems={handleStageItems}
            onValidationMessage={(msg) => setLocalNotice(msg)}
            onScanLocalData={handleScanLocalData}
          />

          <BatchQueueTable
            batches={batches}
            stagedItems={stagedItems}
            activeMarkets={activeMarkets}
            narrationStates={narrationStates}
            isSubmitting={isSubmitting}
            pendingTaskIds={pendingTaskIds}
            onSubmitStagedAll={() => void submitStagedSubset(stagedItems)}
            onSubmitStagedItem={(itemKey) => {
              const target = stagedItems.find((item) => item.key === itemKey);
              if (target) void submitStagedSubset([target]);
            }}
            onRenameStagedItem={handleRenameStagedItem}
            onUpdateStagedSteps={handleUpdateStagedSteps}
            onUpdateStagedMarkets={handleUpdateStagedMarkets}
            onBulkApplyStagedSteps={handleBulkApplyStagedSteps}
            filmControls={filmControls}
            onUpdateStagedFilm={handleUpdateStagedFilm}
            onUpdateStagedOcrBand={handleUpdateStagedOcrBand}
            onBulkApplyStagedOcrBand={handleBulkApplyStagedOcrBand}
            onRemoveStagedItem={handleRemoveStagedItem}
            onClearStagedItems={() => setStagedItems([])}
            onCancelTask={(taskId) => void cancelTask(taskId)}
            onRetryTask={(taskId) => void retryTask(taskId)}
            onUpdateTask={updateTask}
            onDeleteTask={deleteTask}
            onRetryAllFailed={() => void handleRetryAllFailed()}
            onOpenSrtCompare={(task, code) => {
              setCompareInitialTab("subtitles");
              handleOpenSrtCompare(task, code);
            }}
            onOpenOcrConfig={(task) => {
              setCompareInitialTab("ocr");
              handleOpenSrtCompare(task);
            }}
          />
        </div>
      ) : activeStep === 2 || activeStep === 3 ? (
        <div className="space-y-4">
          {/* Compact TTS Provider & Concurrency Bar (Step 3 TTS only) */}
          {activeStep === 3 && (
            <TtsProviderBar
              marketConfig={marketConfig}
              onOpenMarkets={() => setActiveWorkspace("markets")}
            />
          )}

          {activeStep === 2 && (
            <TranslationCostPanel />
          )}

          {activeStep === 2 ? (
            <TranslateQueueTable
              batches={batches}
              activeMarkets={activeMarkets}
              selectedMarketId={selectedMarketId}
              pendingTaskIds={pendingTaskIds}
              translatingTaskIds={translatingTaskIds}
              filmControls={filmControls}
              onUpdateTask={updateTask}
              onTranslateTask={(task) => void handleTranslateTask(task)}
              onCancelTranslate={(task) => void handleCancelTranslate(task)}
              onOpenSrtCompare={handleOpenSrtCompare}
              onDeleteTask={deleteTask}
              onGoToSrtStep={() => handleStepClick(1)}
            />
          ) : (
            <>
              <TtsQueueTable
                batches={batches}
                activeMarkets={activeMarkets}
                selectedMarketId={selectedMarketId}
                activeTtsProvider={marketConfig?.ttsProvider ?? "omnivoice"}
                narrationStates={narrationStates}
                pendingTaskIds={pendingTaskIds}
                generatingTtsKeys={generatingTtsKeys}
                onUpdateTask={updateTask}
                onSelectVideo={(task, marketId) =>
                  setSelectedTtsVideo({ taskId: task.id, marketId })
                }
                onGenerateTts={(task, marketId, options) =>
                  void handleGenerateTtsFromList(task, marketId, options)
                }
                onCancelTts={(task) => void handleCancelTts(task)}
                onDeleteTask={deleteTask}
                onGoToTranslateStep={() => handleStepClick(2)}
                onGoToSrtStep={() => handleStepClick(1)}
              />
              {(() => {
                const activeTtsTask = selectedTtsVideo
                  ? batches
                      .flatMap((b) => b.tasks)
                      .find((t) => t.id === selectedTtsVideo.taskId) ?? null
                  : null;
                if (!activeTtsTask || !selectedTtsVideo) return null;
                return (
                  <NarrationPanel
                    key={`${activeTtsTask.id}:${selectedTtsVideo.marketId}`}
                    task={activeTtsTask}
                    marketId={selectedTtsVideo.marketId}
                    activeMarkets={activeMarkets}
                    activeTtsProvider={marketConfig?.ttsProvider ?? "omnivoice"}
                    onChangeMarket={(nextMarketId) =>
                      setSelectedTtsVideo({
                        taskId: activeTtsTask.id,
                        marketId: nextMarketId,
                      })
                    }
                    onClose={() => {
                      setSelectedTtsVideo(null);
                      void refreshNarrationStates();
                    }}
                    onStateChange={refreshNarrationStates}
                  />
                );
              })()}
            </>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          <RenderQueueTable
            batches={batches}
            activeMarkets={activeMarkets}
            selectedMarketId={selectedMarketId}
            narrationStates={narrationStates}
            renderJobs={renderJobs}
            pendingTaskIds={pendingTaskIds}
            startingRenderKeys={startingRenderKeys}
            onUpdateTask={updateTask}
            onStartRender={(task, marketId, subtitleConfig, force) =>
              void handleStartRender(task, marketId, subtitleConfig, force)
            }
            onStartRenderAllForTask={(task, subtitleConfig) =>
              void handleStartRenderAllForTask(task, subtitleConfig)
            }
            onCancelRender={(task) => void handleCancelRender(task)}
            onRefreshRenderJobs={() => void refreshRenderJobs()}
            onPreviewVideo={(task, marketId) => {
              const m = activeMarkets.find((item) => item.id === marketId);
              setPreviewRenderTarget({
                taskId: task.id,
                marketId,
                videoTitle: task.fileName,
                marketLabel: m ? `[${m.code}] ${m.name}` : "Thị trường",
              });
            }}
            onDeleteTask={deleteTask}
            onGoToTtsStep={() => handleStepClick(3)}
            getAccessToken={getAccessToken}
          />

          {previewRenderTarget ? (() => {
            const readyMarketsForPreview = activeMarkets
              .filter(
                (m) =>
                  renderJobs[`${previewRenderTarget.taskId}:${m.id}`]?.state ===
                  "ready"
              )
              .map((m) => ({ marketId: m.id, code: m.code, name: m.name }));
            return (
              <RenderPreviewModal
                taskId={previewRenderTarget.taskId}
                marketId={previewRenderTarget.marketId}
                videoTitle={previewRenderTarget.videoTitle}
                marketLabel={previewRenderTarget.marketLabel}
                availableMarkets={readyMarketsForPreview}
                onSelectMarket={(nextMarketId) => {
                  const m = activeMarkets.find(
                    (item) => item.id === nextMarketId
                  );
                  setPreviewRenderTarget((prev) =>
                    prev
                      ? {
                          ...prev,
                          marketId: nextMarketId,
                          marketLabel: m
                            ? `[${m.code}] ${m.name}`
                            : "Thị trường",
                        }
                      : null
                  );
                }}
                getAccessToken={getAccessToken}
                onDownload={() => {
                  const targetTask = batches
                    .flatMap((b) => b.tasks)
                    .find((t) => t.id === previewRenderTarget.taskId);
                  if (targetTask) {
                    void handleDownloadRenderedVideo(
                      targetTask,
                      previewRenderTarget.marketId
                    );
                  }
                }}
                onClose={() => setPreviewRenderTarget(null)}
              />
            );
          })() : null}
        </div>
      )}

      {openTable && openFilm && (
        <FilmCharactersModal
          key={openFilm.id}
          film={openFilm}
          markets={activeMarkets.filter((m) => openTable.marketIds.includes(m.id))}
          initialMarketId={openTable.marketId}
          onRenamed={keepFilm}
          onClose={() => setOpenTable(null)}
        />
      )}

      <SrtCompareModal
        initialTab={compareInitialTab}
        taskId={activeCompareTask?.id ?? null}
        batchId={activeCompareTask?.batchId ?? null}
        fileName={activeCompareTask?.fileName ?? null}
        videoDurationSec={activeCompareTask?.duration ?? null}
        getAccessToken={getAccessToken}
        onRerunOcrStarted={() => {
          void refreshState();
        }}
        srtSourceEngine={activeCompareTask?.srtSourceEngine ?? null}
        onDownloadOriginal={() => {
          if (activeCompareTask) {
            void handleDownloadTaskSrt(
              activeCompareTask.id,
              activeCompareTask.fileName,
              false
            );
          }
        }}
        onDownloadLabeled={() => {
          if (activeCompareTask) void handleDownloadTaskSrt(activeCompareTask.id, activeCompareTask.fileName, true);
        }}
        isOpen={Boolean(compareTaskId)}
        data={compareData}
        isLoading={isLoadingCompare}
        errorMessage={compareError}
        isTranslatingAction={
          Boolean(compareTaskId && translatingTaskIds[compareTaskId])
        }
        viewMode={compareViewMode}
        onChangeViewMode={handleChangeCompareViewMode}
        onClose={() => {
          setCompareTaskId(null);
          setCompareMarketCode(null);
          setCompareInitialTab("subtitles");
          setCompareViewMode("single");
          setCompareData(null);
          setCompareError("");
        }}
        onRefresh={() => {
          if (compareTaskId) {
            void loadSrtCompare(compareTaskId, compareMarketCode, {
              allMarkets: compareViewMode === "parallel",
            });
          }
        }}
        onSelectMarketTab={(code) => {
          if (compareTaskId) {
            void loadSrtCompare(compareTaskId, code, {
              allMarkets: compareViewMode === "parallel",
            });
          }
        }}
        onTranslateNow={() => {
          if (activeCompareTask) {
            void handleTranslateTask(activeCompareTask);
          }
        }}
        onDownloadTranslated={(code) => {
          if (activeCompareTask) {
            void handleDownloadTranslatedSrt(activeCompareTask, code);
          }
        }}
      />
    </div>
  );
}
