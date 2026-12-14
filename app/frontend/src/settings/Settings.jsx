import './Settings.css'
import { useEffect, useId, useState } from 'react'
import { RECORD_MODE } from '../shared/config/recordMode'
import { ASSISTANT_ENABLED, NUCLEOME_ENABLED, PLAY_ENABLED } from '../shared/config/features'
import { settingsTabs, resolveSettingsSection } from './settingsNavigation'
import TabList from './SettingsTabList'
import BackupRestore from './BackupRestore'
import StorageStatsSection from './StorageStatsSection'
import AdditionalDataSection from './AdditionalDataSection'
import IsoPathSection from './IsoPathSection'
import SlippiPathSection from './SlippiPathSection'
import MeleeUnlockedSection from './MeleeUnlockedSection'
import ClearStorageSection from './ClearStorageSection'
import DiscordSection from './DiscordSection'
import VolumeSection from './VolumeSection'
import SetupSection from './SetupSection'
import UpdateSection from './UpdateSection'
import BugReportSection from './BugReportSection'
import AccountSection from './AccountSection'
import CreditsSection from './CreditsSection'
import VaultSection from '../tracker/cloud/VaultSection'
import StorageLocationSection from './StorageLocationSection'
import ReplayFoldersSection from './ReplayFoldersSection'
import McpSection from './McpSection'
import ModelImportToolsSection from './ModelImportToolsSection'
import CreationToolkitSection from './CreationToolkitSection'
import StartggSection from './StartggSection'
import ExportSkinsSection from './ExportSkinsSection'

const tabs = settingsTabs({ assistant: ASSISTANT_ENABLED, tracker: NUCLEOME_ENABLED, unlocked: PLAY_ENABLED, record: RECORD_MODE })

function SettingsPanel({ id, active, children }) {
  return <section id={id} role="tabpanel" aria-labelledby={id + '-tab'} hidden={!active}
    tabIndex={0} className="settings-category-panel">{children}</section>
}

export default function Settings({ metadata, onOpenFirstRunSetup, mode = 'nucleus', section, onSectionChange,
  unlockedRef, unlockedFighters = false, visible = true }) {
  const [localSection, setLocalSection] = useState(null)
  const [backupBusy, setBackupBusy] = useState(false)
  const prefix = useId()
  const requested = section === undefined ? localSection : section
  const selected = resolveSettingsSection(mode, requested, tabs)
  const [visited, setVisited] = useState(() => new Set())
  useEffect(() => {
    if (!visible) return
    setVisited(current => current.has(selected.section) ? current : new Set([...current, selected.section]))
  }, [selected.section, visible])

  const select = id => { setLocalSection(id); onSectionChange?.(id) }
  const shown = id => visible && selected.section === id
  const cards = {
    general: <>
      <VolumeSection />
      {!RECORD_MODE && <UpdateSection />}
      <DiscordSection />
      {!RECORD_MODE && <BugReportSection />}
      <CreditsSection />
    </>,
    setup: <>
      <IsoPathSection active={shown('setup')} />
      <SlippiPathSection active={shown('setup')} />
      <SetupSection onOpenFirstRunSetup={onOpenFirstRunSetup} />
    </>,
    account: <><AccountSection active={shown('account')} />{NUCLEOME_ENABLED && <StartggSection />}</>,
    storage: <><StorageLocationSection /><BackupRestore onBusyChange={setBackupBusy} /></>,
    nucleus: <>
      {unlockedFighters && <MeleeUnlockedSection />}
      <ExportSkinsSection backupBusy={backupBusy} />
      <AdditionalDataSection active={shown('nucleus')} />
      <StorageStatsSection metadata={metadata} />
      <ClearStorageSection metadata={metadata} />
    </>,
    ai: <><McpSection /><ModelImportToolsSection /><CreationToolkitSection /></>,
    replays: <ReplayFoldersSection active={shown('replays')} />,
    cloud: <VaultSection active={shown('cloud')} onOpenAccount={RECORD_MODE ? undefined : () => select('account')} />,
    unlocked: <div ref={unlockedRef} />,
  }
  const renderCards = id => (shown(id) || visited.has(id)) && (
    <div className={'settings-category-cards' + (id === 'cloud' ? ' settings-cloud-cards' : '')}>{cards[id]}</div>
  )

  return (
    <div className="settings-container">
      <div className="settings-content">
        <h2>Settings</h2>
        <div className="settings-layout">
          <TabList items={tabs} selected={selected.tab} select={select} prefix={prefix} label="Settings categories" vertical />
          <div className="settings-panels">
            {tabs.map(tab => {
              const active = selected.tab === tab.id
              const subPrefix = prefix + '-' + tab.id
              return (
                <SettingsPanel key={tab.id} id={subPrefix} active={active}>
                  {tab.sections ? (
                    <>
                      {tab.sections.length > 1 && <TabList items={tab.sections}
                        selected={active ? selected.section : tab.sections[0].id}
                        select={select} prefix={subPrefix} label={tab.label + ' settings'} />}
                      {tab.sections.map(({ id }) => tab.sections.length > 1 ? (
                        <SettingsPanel key={id} id={subPrefix + '-' + id} active={selected.section === id}>
                          {renderCards(id)}
                        </SettingsPanel>
                      ) : renderCards(id))}
                    </>
                  ) : renderCards(tab.id)}
                </SettingsPanel>
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}
