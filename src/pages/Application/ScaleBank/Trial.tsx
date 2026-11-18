import { Alert, Button, Flex, InputNumber, Select, Table } from 'antd';
import { useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import * as S from './service';

export default function Trial({
  items,
  source,
}: {
  items: S.Item[];
  source: { name: string } | { template: string; values: S.Values };
}) {
  const [answers, setAnswers] = useState<Record<number, number | null>>({});
  const [result, setResult] = useState<S.TrialResult>();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const change = (index: number, value: number | null) => {
    setAnswers((previous) => ({ ...previous, [index]: value }));
    setResult(undefined);
    setError('');
  };
  const calculate = async () => {
    setLoading(true);
    setError('');
    setResult(undefined);
    try {
      const responses = items.map((_, index) => ({
        idx: index + 1,
        answered: answers[index] != null,
        score: answers[index] ?? null,
      }));
      setResult(await S.preview({ ...source, responses }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  };
  return (
    <Flex vertical gap={12}>
      <Table
        size="small"
        pagination={false}
        dataSource={items.map((item, index) => ({ ...item, index }))}
        rowKey="index"
        locale={{ emptyText: '请先维护题目' }}
        columns={[
          {
            title: '顺序',
            dataIndex: 'index',
            width: 64,
            render: (index) => index + 1,
          },
          { title: '题目', dataIndex: 'parameter' },
          { title: '评分说明', dataIndex: 'description', responsive: ['md'] },
          {
            title: '试算分值',
            width: 240,
            render: (_, item) =>
              item.kind === 'Choices' ? (
                <Select
                  aria-label={`第 ${item.index + 1} 题试算分值`}
                  placeholder="未作答"
                  style={{ width: '100%' }}
                  allowClear
                  disabled={loading}
                  value={answers[item.index] ?? undefined}
                  options={item.options.flatMap((choice) =>
                    choice.score == null
                      ? []
                      : [
                          {
                            value: choice.score,
                            label: `${choice.score} 分 · ${choice.label}`,
                          },
                        ],
                  )}
                  onChange={(value) => change(item.index, value ?? null)}
                />
              ) : (
                <InputNumber
                  aria-label={`第 ${item.index + 1} 题试算分值`}
                  placeholder="未作答"
                  disabled={loading}
                  min={item.minimum ?? undefined}
                  max={item.maximum ?? undefined}
                  precision={0}
                  value={answers[item.index] ?? null}
                  onChange={(value) => change(item.index, value)}
                />
              ),
          },
        ]}
      />
      <Flex gap={12} wrap>
        <Button loading={loading} disabled={!items.length} onClick={calculate}>
          计算得分
        </Button>
        <Button
          disabled={loading}
          onClick={() => {
            setAnswers({});
            setResult(undefined);
            setError('');
          }}
        >
          清空试算
        </Button>
      </Flex>
      {error && <Alert type="error" showIcon title={error} />}
      {result && (
        <Alert
          type="success"
          showIcon
          title={`试算得分 ${result.total} 分`}
          description={`已作答 ${result.answered} / ${result.count} 题 · 完整作答总分范围 ${result.range[0]}–${result.range[1]} 分`}
        />
      )}
    </Flex>
  );
}
