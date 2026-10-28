const assert=require('node:assert/strict'),R=require('../rehab/public/js/assessment_charts.js');
const make=(name,time='2026-10-28 10:00:00',episode='TEST_IP',score=0)=>({name,assessed_at:time,submitted_at:'2026-10-28 14:00:00',company:'TEST_COMPANY',template_digest:'TEST_VERSION',total_score:score,scores:[score],episode:{kind:episode?'Inpatient':'Unlinked',inpatient_record:episode,patient_encounter:''}});
let checks=0;function check(fn){fn();checks++;}
check(()=>assert.deepEqual(R.chronological([make('B','2026-10-28 11:00:00'),make('A')]).map(r=>r.name),['A','B']));
check(()=>assert.deepEqual(R.series([make('A'),make('B','2026-10-28 11:00:00','TEST_IP',2)]).differences.B,{name:'A',difference:2}));
check(()=>assert.equal(R.series([make('A'),make('B','2026-10-28 11:00:00','OTHER',2)]).segments.length,0));
check(()=>assert.equal(R.series([make('A','2026-10-28 10:00:00',''),make('B','2026-10-28 11:00:00','',2)]).segments.length,0));
check(()=>assert.equal(R.series([make('A',null),make('B')]).undated.length,1));
check(()=>assert.deepEqual(R.series([make('A'),make('B'),make('C','2026-10-28 11:00:00')]).differences,{}));
check(()=>assert.equal(R.series([make('A','2026-10-28 10:00:00','TEST_IP',0),make('B','2026-10-28 11:00:00','TEST_IP',-2)],1).differences.B.difference,-2));
check(()=>assert.equal(R.coordinate('2026-10-28 10:00:01')-R.coordinate('2026-10-28 10:00:00'),1000));
check(()=>assert.equal(R.coordinate('2026-10-28 10:00:00.001')-R.coordinate('2026-10-28 10:00:00'),1));
check(()=>assert.throws(()=>R.coordinate('2026-10-28'),/时间/));
check(()=>assert.throws(()=>R.series([make('A')],2),/项目/));
check(()=>assert.equal(R.series([make('A'),{...make('B','2026-10-28 11:00:00'),template_digest:'OTHER'}]).segments.length,0));
console.log(JSON.stringify({passed:true,checks,synthetic_only:true}));
