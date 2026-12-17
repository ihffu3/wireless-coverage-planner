import { useEffect, useMemo, useSyncExternalStore } from 'react';
import { api } from './api';
import { ExperimentBrowserController } from './pagedExperimentState';
import type { ExperimentKindFilter, ExperimentScope } from './experimentPresentation';

export function useExperimentBrowser(projectId: string, sessionKey: string, enabled: boolean) {
  const controller = useMemo(() => new ExperimentBrowserController(api), []);
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);
  useEffect(() => {
    controller.configure(projectId, sessionKey, enabled);
    return () => controller.configure(projectId, sessionKey, false);
  }, [controller, projectId, sessionKey, enabled]);
  return {
    ...state,
    refresh: () => controller.refresh(),
    retry: () => controller.retry(),
    nextPage: () => controller.nextPage(),
    previousPage: () => controller.previousPage(),
    select: (id: string) => controller.select(id),
    setScope: (scope: ExperimentScope) => controller.setScope(scope),
    setKind: (kind: ExperimentKindFilter) => controller.setKind(kind),
    reset: () => controller.reset(),
  };
}
