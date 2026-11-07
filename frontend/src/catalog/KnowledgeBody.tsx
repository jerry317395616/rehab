import { Button, Image, List, Space, Tag, Typography } from 'antd';
import type { Row } from '../services/types';

export function KnowledgeMedia({ item }: { item: Row }) {
  if (item.media_kind === 'Image')
    return <Image src={item.url} alt={item.title} width="100%" style={{ maxWidth: 480 }} />;
  if (item.media_kind === 'Video')
    return (
      <video controls preload="metadata" src={item.url} style={{ width: 640, maxWidth: '100%' }}>
        <track kind="captions" />
      </video>
    );
  return (
    <Button href={item.url} target="_blank" rel="noopener noreferrer">
      打开 PDF 原文
    </Button>
  );
}

/** Approved article body composition, shared by staff and the patient-owned projection. */
export function KnowledgeBody({ content, media }: { content: Row; media: Row[] }) {
  return (
    <Space direction="vertical" style={{ display: 'flex' }}>
      <Typography.Paragraph>{content.summary}</Typography.Paragraph>
      <Space wrap>
        {(content.tags || []).map((tag: string) => (
          <Tag key={tag}>{tag}</Tag>
        ))}
      </Space>
      {(content.blocks || []).map((block: Row) => {
        const item = media.find((row) => row.name === block.media);
        return (
          <Space key={block.key} direction="vertical" style={{ display: 'flex' }}>
            {block.kind === 'Heading' ? (
              <Typography.Title level={4}>{block.text}</Typography.Title>
            ) : block.kind === 'Paragraph' ? (
              <Typography.Paragraph>{block.text}</Typography.Paragraph>
            ) : block.kind === 'Bullets' ? (
              <List
                size="small"
                dataSource={block.items}
                renderItem={(text: string, index) => (
                  <List.Item>
                    {index + 1}. {text}
                  </List.Item>
                )}
              />
            ) : (
              <>
                {item && <KnowledgeMedia item={item} />}
                <Typography.Paragraph>{block.caption}</Typography.Paragraph>
              </>
            )}
          </Space>
        );
      })}
      {content.references?.length > 0 && (
        <List
          header="参考来源"
          dataSource={content.references}
          renderItem={(row: Row) => (
            <List.Item>
              <Space direction="vertical">
                <Typography.Link href={row.url} target="_blank" rel="noopener noreferrer">
                  {row.title}
                </Typography.Link>
                <Typography.Text>{row.note}</Typography.Text>
              </Space>
            </List.Item>
          )}
        />
      )}
    </Space>
  );
}
