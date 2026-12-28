/** Fixed host workflow definitions, never a caller-supplied command or goal. */
import {digest} from './browser-receipt-storage.mjs';

export const V1='isolated_browser_workflow_v1';
export const V2='isolated_browser_goal_workflow_v2';
export const FIXTURE='output/playwright/evidence-relevance/matching-export.json';
const GOAL={
 id:'historical-context',
 text:'Historical assessment context remains distinguishable from owner reports.',
 sourceEventIds:['intent'],
 expectedBehavior:'Display historical assessment separately from recorded owner reports.',
 userSteps:['Read the historical assessment and recorded observation summary.','Open the goal and return to its remediation card.']
};
const REQUIREMENT='assessment-context-acceptance';
const v1=['historicalImport','freshImport','sourceFocus','historicalUnchanged','missingRejected','reloadUnchanged','attributionPreserved'];
const v2=[...v1,'goalNavigation','goalReturn','ownerReportPersisted','assessmentSeparated','verificationReturn','ownerAttributionPreserved'];
export function workflowChecks(workflow){return workflow===V1?v1:workflow===V2?v2:null;}
export function fixedGoal(exported){
 const goal=exported?.goals?.find(g=>g.id===GOAL.id);
 const intent=exported?.events?.find(e=>e.id==='intent');
 if(exported?.projectId!=='synthetic-evidence-relevance'||exported?.dataLabel!=='TEST DATA'||digest(goal??null)!==digest(GOAL)||intent?.requirementRevision!==REQUIREMENT)return null;
 return {goalId:GOAL.id,requirementRevision:REQUIREMENT,requirementHash:digest({goal:GOAL,requirementRevision:REQUIREMENT})};
}
export function boundGoal({observation,revision,fixtureHash}){
 const review=observation?.current;
 const requirement=fixedGoal(review?.export);
 if(!requirement||review.version!==2||review.export.revision!==revision||typeof review.id!=='string'||!/^review-[0-9a-f]{24}$/.test(review.id)||typeof fixtureHash!=='string'||!/^[0-9a-f]{64}$/.test(fixtureHash))return null;
 const reported=review.observations;
 if(!Array.isArray(reported)||reported.length!==1||reported[0].goalId!==requirement.goalId||reported[0].revision!==revision||reported[0].basis!=='owner_reported'||reported[0].result!=='pass')return null;
 return {...requirement,fixtureHash,reviewId:review.id,reviewVersion:review.version,revision};
}
