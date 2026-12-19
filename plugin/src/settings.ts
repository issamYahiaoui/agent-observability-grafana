import { usePluginContext } from '@grafana/data';

/** Uids of the data sources the pages read from. */
export interface Sources {
  tempo: string;
  loki: string;
  prometheus: string;
}

export type Settings = Partial<Sources>;

export const DEFAULT_SOURCES: Sources = { tempo: 'tempo', loki: 'loki', prometheus: 'prometheus' };

export const withDefaults = (settings: Settings | undefined): Sources => ({
  tempo: settings?.tempo || DEFAULT_SOURCES.tempo,
  loki: settings?.loki || DEFAULT_SOURCES.loki,
  prometheus: settings?.prometheus || DEFAULT_SOURCES.prometheus,
});

export const useSources = () => withDefaults(usePluginContext()?.meta.jsonData);
