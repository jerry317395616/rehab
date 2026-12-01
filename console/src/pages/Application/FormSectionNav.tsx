import { Button } from 'antd';
import { useRef } from 'react';
import styles from './FormSectionNav.module.css';

export default function FormSectionNav({
  sections,
}: {
  sections: (string | false | null | undefined)[];
}) {
  const ref = useRef<HTMLElement>(null);
  const names = sections.filter((name): name is string => !!name);
  if (names.length < 2) return null;

  function jump(name: string) {
    const form = ref.current?.closest('form');
    const target = Array.from(
      form?.querySelectorAll<HTMLElement>('[data-form-section]') ?? [],
    ).find((element) => element.dataset.formSection === name);
    if (target) {
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: 'start', behavior: 'instant' });
    }
  }

  return (
    <nav aria-label="表单分区导航" className={styles.nav} ref={ref}>
      <span className={styles.caption}>跳至</span>
      {names.map((name) => (
        <Button
          type="text"
          size="small"
          key={name}
          onClick={() => jump(name)}
          aria-label={`定位到${name}`}
        >
          {name}
        </Button>
      ))}
    </nav>
  );
}
