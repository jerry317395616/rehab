import {
  ContactsOutlined,
  IdcardOutlined,
  MedicineBoxOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { type ReactNode, useId } from 'react';
import styles from './PersonnelDrawer.module.css';
import { plans, type Scenario } from './personnelForm';

const scenarioDetails = {
  internal: { icon: MedicineBoxOutlined, description: '员工与医务档案' },
  staff: { icon: IdcardOutlined, description: '员工档案' },
  external: { icon: ContactsOutlined, description: '医务档案' },
  account: { icon: SafetyCertificateOutlined, description: '登录与康复岗位' },
};

export function ScenarioChoices({
  value,
  onChange,
  choices,
  disabled,
  id,
}: {
  value?: Scenario;
  onChange?: (value: Scenario) => void;
  choices: Scenario[];
  disabled?: boolean;
  id?: string;
}) {
  const group = useId();
  return (
    <div className={styles.scenarios} role="radiogroup" aria-label="办理类型">
      {choices.map((choice, index) => {
        const { icon: Icon, description } = scenarioDetails[choice];
        const selected = choice === value;
        return (
          <label
            className={styles.scenario}
            key={choice}
            data-selected={selected}
            data-disabled={disabled || undefined}
          >
            <span className={styles.scenarioIcon} aria-hidden="true">
              <Icon />
            </span>
            <input
              id={index === 0 ? id : undefined}
              name={group}
              type="radio"
              value={choice}
              checked={selected}
              disabled={disabled}
              onChange={() => onChange?.(choice)}
              aria-label={plans[choice]}
              aria-describedby={`${group}-${choice}`}
            />
            <span className={styles.scenarioTitle}>{plans[choice]}</span>
            <span
              className={styles.scenarioDescription}
              id={`${group}-${choice}`}
            >
              {description}
            </span>
          </label>
        );
      })}
    </div>
  );
}

export function Section({
  title,
  icon,
  children,
  extra,
}: {
  title: string;
  icon: ReactNode;
  children: ReactNode;
  extra?: ReactNode;
}) {
  const heading = useId();
  return (
    <section
      className={styles.section}
      aria-labelledby={heading}
      data-form-section={title}
      tabIndex={-1}
    >
      <div className={styles.sectionHeading}>
        <h3 id={heading}>
          <span className={styles.sectionIcon} aria-hidden="true">
            {icon}
          </span>
          {title}
        </h3>
        {extra}
      </div>
      <div className={styles.fields}>{children}</div>
    </section>
  );
}
