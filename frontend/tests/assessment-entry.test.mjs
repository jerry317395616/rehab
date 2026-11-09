import test from 'node:test';
import assert from 'node:assert/strict';
import {assessmentEntry,assessmentProgress} from '../src/clinical/assessment-entry.mjs';
const definition={parameters:[{idx:1},{idx:2},{idx:3}]};
const base={answers:[{idx:1,state:'Answered',score:0,actor:'nurse',actor_name:'姓名'},{idx:2,state:'Answered',score:null},{idx:3,state:'Unanswered',score:null}],conclusion:'原草稿'};
test('床旁分页保留当前草稿未显示的题项，零分与缺分分别提交',()=>{
 const value=assessmentEntry({answers:[{state:'Answered',score:0}]},base,definition);
 assert.deepEqual(value.answers,[{idx:1,state:'Answered',score:0,reason:''},{idx:2,state:'Answered',score:null,reason:''},{idx:3,state:'Unanswered',score:null,reason:''}]);
 assert.equal(value.conclusion,'原草稿');assert.deepEqual(assessmentProgress(value,definition),{answered:1,total:3,complete:false,percent:33});
});
test('明确清空草稿字段不能恢复旧值，无法评估不携带以前分值',()=>{
 const value=assessmentEntry({conclusion:undefined,answers:[{state:'Unable',reason:'【演示】未测量'}]},base,definition);
 assert.equal(value.conclusion,'');assert.equal(value.answers[0].score,null);assert.equal(value.answers[0].reason,'【演示】未测量');
});
test('客户端草稿仅发送可编辑临床字段，日期沿用医院本地时间',()=>{
 const value=assessmentEntry({patient:'other',native_modified:'forged',observed_at:{format:format=>{assert.equal(format,'YYYY-MM-DD HH:mm:ss');return '2026-11-09 09:30:00';}}},base,definition);
 assert.equal(value.observed_at,'2026-11-09 09:30:00');assert(!Object.hasOwn(value,'patient'));assert(!Object.hasOwn(value,'native_modified'));assert(!Object.hasOwn(value.answers[0],'actor'));
});
