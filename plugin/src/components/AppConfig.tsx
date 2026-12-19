import { css } from '@emotion/css';
import type { AppPluginMeta, GrafanaTheme2, PluginConfigPageProps } from '@grafana/data';
import { DataSourcePicker, getBackendSrv } from '@grafana/runtime';
import { Alert, Button, Field, useStyles2 } from '@grafana/ui';
import React, { useState } from 'react';

import { errorText } from '../api';
import { withDefaults, type Settings, type Sources } from '../settings';

export type AppConfigProps = PluginConfigPageProps<AppPluginMeta<Settings>>;

const FIELDS: Array<{ source: keyof Sources; label: string; description: string }> = [
  { source: 'tempo', label: 'Tempo', description: 'Runs, steps, tokens and cost' },
  { source: 'loki', label: 'Loki', description: 'Messages, when the collector captures them' },
  {
    source: 'prometheus',
    label: 'Prometheus',
    description: 'Tool statistics over time ranges with too many runs to read one by one',
  },
];

const AppConfig = ({ plugin }: AppConfigProps) => {
  const s = useStyles2(getStyles);
  const { id, enabled, pinned, jsonData } = plugin.meta;
  const [sources, setSources] = useState(() => withDefaults(jsonData));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const save = async (event: React.SyntheticEvent) => {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      await getBackendSrv().post(`/api/plugins/${id}/settings`, { enabled, pinned, jsonData: sources });
      // Grafana hands settings to a plugin when the page loads, and offers no way to refresh them.
      window.location.reload();
    } catch (e) {
      setError(errorText(e));
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} className={s.form}>
      <p>Choose where Beacon reads from. These are the data sources your collector sends agent telemetry to.</p>
      {FIELDS.map(({ source, label, description }) => (
        <Field key={source} label={label} description={description} htmlFor={`beacon-${source}`}>
          {/* The picker names every input "Select a data source", so the group says which one it is. */}
          <div role="group" aria-label={label}>
            <DataSourcePicker
              inputId={`beacon-${source}`}
              type={source}
              current={sources[source]}
              onChange={({ uid }) => setSources({ ...sources, [source]: uid })}
              noDefault
            />
          </div>
        </Field>
      ))}
      {error && (
        <Alert severity="error" title="Settings were not saved">
          {error}
        </Alert>
      )}
      <Button type="submit" disabled={saving}>
        {saving ? 'Saving' : 'Save settings'}
      </Button>
    </form>
  );
};

const getStyles = (theme: GrafanaTheme2) => ({
  form: css({ maxWidth: theme.spacing(60) }),
});

export default AppConfig;
