"""
Quiz-aware DistilBERT v2  (standalone: quiz_utils + quiz bank embedded).

v14: NEW env switch FULL_TRAIN=1 -> final models train on train+validation (about 12% more data) for a fixed EPOCHS (default 4),
  no early stopping. Holdout is untouched. Default (FULL_TRAIN unset) behaves exactly like v13.
  PowerShell:  $env:FULL_TRAIN="1"; python distilbert_train_eval_v14.py --seeds 42 1 2 3 4 5 6
v13: DEFAULTS = ORIGINAL v9 TRAINING SETTINGS (distilbert-multilingual, lr 4e-5, 4 epochs, smoothing 0.1, class weights 0.5,
  best epoch by eval_loss) + the SAFE additions only: seed ENSEMBLE, no threshold/bias tuning, collapse guard.
  Every other v11/v12 change is now an env switch so you can test ONE at a time, e.g.
    set EPOCHS=8 ; set BEST_METRIC=f1 ; set LABEL_SMOOTHING=0 ; set CW_POWER=0   (PowerShell: $env:EPOCHS=8)
  v12 test result: those changes together gave ensemble 88.4% (single seeds 86.8%), i.e. NOT better.
v11 notes (history): (1) probability ENSEMBLE over seeds is now computed + reported + saved,
  (2) threshold / class-bias tuning REMOVED from the pipeline (cannot fix learning->ambiguous; bias hurt on tiny val),
  (3) best epoch chosen by validation macro-F1 (not eval_loss), EPOCHS 4->8, patience 3,
  (4) v12: backbone REVERTED to distilbert-multilingual, lr 4e-5 (xlm-roberta-base collapsed to one class in v11),
  (5) label smoothing 0.1 -> 0 and class weights off (CW_POWER 0) -- weights slightly favoured 'ambiguous' over 'learning'.
  Override any of them without editing: BASE_MODEL=... LR=... EPOCHS=... python this_file.py

v3: quiz-match hint rebuilt (QuizMatcher) so same-topic / other-topic exam questions no longer get 'high'.

Changes vs v1:
  1. 4 epochs, best model chosen by eval_loss, early stopping, label smoothing   (less overfit / overconfidence)
  2. Similarity bucket ([quiz match: high/mid/low/none]) prepended to the quiz context
  3. Softened class weights (cw ** CW_POWER) + cheating-probability threshold tuned on validation (fewer false flags)
  4. Multiple seeds -> mean +/- std, for DistilBERT and raw vs thresholded predictions
  5. Error analysis dump: learning->cheating and cheating->learning rows to CSV

Run:
  python distilbert_train_eval_v2_standalone.py --seeds 42 1 2
  python distilbert_train_eval_v2.py --baseline-only
"""
import argparse, json, os, pickle, re
from collections import defaultdict
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, classification_report, confusion_matrix,
                             f1_score, fbeta_score)
from sklearn.model_selection import GroupShuffleSplit

ap = argparse.ArgumentParser()
ap.add_argument("--baseline-only", action="store_true")
ap.add_argument("--seeds", type=int, nargs="+", default=[42, 1, 2])
ARGS = ap.parse_args()

# =====================================================================
# EMBEDDED quiz_utils  (replaces `from quiz_utils import ...`)
# =====================================================================
NO_QUIZ = ""          # dataset stores "no active quiz" as an empty quiz_context
QUIZ_SEP = " || "     # separator the dataset uses between quiz questions

# The 25 generated quizzes (5 topics x 5 styles). Quiz #5 of every topic is the HOLDOUT quiz.
# Identical to the quizzes you shared; dataset quiz_context == QUIZ_SEP.join(questions) for every row.
QUIZ_BANK = json.loads(r'''
{
 "GEN-PSY-1": {
  "topic": "Psychology",
  "title": "Psychology - Quiz 1",
  "source": "generated_pdf",
  "split": "train",
  "style": "short direct",
  "questions": [
   "Define psychology and explain its main objectives.",
   "What is the difference between classical conditioning and operant conditioning?",
   "Define working memory and explain its role in information processing.",
   "What is the difference between intrinsic and extrinsic motivation?",
   "Explain the concept of cognitive dissonance with an example.",
   "What is the difference between positive reinforcement and negative reinforcement?",
   "Define personality and identify two major approaches to studying personality.",
   "What is the role of the hypothalamus in human behavior?",
   "Explain the difference between correlation and causation in psychological research.",
   "What is social conformity, and how can it influence individual behavior?"
  ]
 },
 "GEN-PSY-2": {
  "topic": "Psychology",
  "title": "Psychology - Quiz 2",
  "source": "generated_pdf",
  "split": "train",
  "style": "long multi-part",
  "questions": [
   "A researcher investigates the relationship between sleep duration and academic performance among university students. (a) Identify the independent and dependent variables if sleep duration is manipulated experimentally. (b) Explain how a control group could be used. (c) Discuss two ethical considerations relevant to this study.",
   "Explain the major stages of Piaget's theory of cognitive development. (a) Identify the four stages. (b) Describe one characteristic of each stage. (c) Discuss one limitation of applying this theory to all children.",
   "A student experiences anxiety before examinations and begins avoiding study sessions. (a) Explain how classical conditioning might contribute to the anxiety. (b) Describe how negative reinforcement could maintain avoidance behavior. (c) Suggest one behavioral intervention and explain its rationale.",
   "Compare Freud's psychoanalytic approach with the humanistic approach to personality. (a) Explain the role of unconscious processes in psychoanalytic theory. (b) Describe self-actualization in humanistic psychology. (c) Identify one major criticism of each approach.",
   "Explain the biological basis of emotion. (a) Describe the role of the amygdala in emotional processing. (b) Explain how the autonomic nervous system contributes to physiological arousal. (c) Discuss why emotional responses can differ between individuals experiencing similar situations.",
   "A psychologist studies whether background music affects memory recall. (a) Formulate a testable hypothesis. (b) Identify a possible confounding variable and explain how to control it. (c) Explain how random assignment could improve the study's internal validity.",
   "Discuss the relationship between stress and health. (a) Distinguish acute stress from chronic stress. (b) Explain how prolonged stress may affect the body. (c) Describe two evidence-based coping strategies.",
   "Explain the major differences between classical and operant conditioning. (a) Define each type of learning. (b) Explain the role of association in classical conditioning. (c) Describe how schedules of reinforcement affect behavior in operant conditioning.",
   "Describe the information-processing approach to human memory. (a) Explain sensory memory, working memory, and long-term memory. (b) Discuss how encoding affects retention. (c) Explain how retrieval cues may improve recall.",
   "Explain the role of social learning in behavior. (a) Describe observational learning. (b) Explain the importance of modeling and vicarious reinforcement. (c) Discuss how these processes may influence aggressive or prosocial behavior."
  ]
 },
 "GEN-PSY-3": {
  "topic": "Psychology",
  "title": "Psychology - Quiz 3",
  "source": "generated_pdf",
  "split": "train",
  "style": "scenario / case-study",
  "questions": [
   "A university student repeatedly checks the door lock because they fear that something terrible will happen if they do not. The behavior temporarily reduces their anxiety. Using psychological concepts, explain how negative reinforcement may maintain the behavior and distinguish ordinary worry from symptoms that may require professional assessment.",
   "A child watches an older sibling receive praise for sharing toys and subsequently begins sharing toys with classmates. Identify the learning process involved and explain the roles of modeling and vicarious reinforcement.",
   "A manager believes that an employee is lazy because the employee arrives late, without considering the employee's unreliable public transport. Analyze this judgment using the fundamental attribution error and explain how situational factors should be considered.",
   "A student remembers the first and last items in a list more accurately than items in the middle. Identify the relevant memory phenomenon and explain how serial position may influence recall.",
   "A group of students privately disagree with a popular opinion but publicly support it because they fear rejection. Explain the difference between normative and informational social influence and identify which process is most relevant to the case.",
   "An adolescent experiments with different career choices, values, and social groups while trying to determine who they want to become. Analyze this behavior using Erikson's theory of psychosocial development.",
   "A participant in a laboratory experiment changes their answers after noticing the researcher's expectations. Explain demand characteristics and researcher expectancy effects, and recommend one method for reducing their influence.",
   "A patient recovering from a traumatic event experiences intense fear when hearing a sound associated with the event. Explain the possible role of conditioned fear and describe how extinction-based treatment may help, noting that fear responses can sometimes return.",
   "An employee reports exhaustion, emotional detachment, and reduced effectiveness after months of excessive workload. Discuss the concept of burnout, identify relevant workplace risk factors, and recommend organizational interventions.",
   "A psychologist finds that two siblings raised in the same household develop different personality traits. Explain how genetic influences, individual experiences, peer relationships, and gene-environment interactions may contribute to these differences."
  ]
 },
 "GEN-PSY-4": {
  "topic": "Psychology",
  "title": "Psychology - Quiz 4",
  "source": "generated_pdf",
  "split": "train",
  "style": "MCQs with options A-D",
  "questions": [
   "Which research method is best suited to determining whether a specific intervention causes a change in behavior under controlled conditions? A) Naturalistic observation B) Randomized controlled experiment C) Case report D) Cross-sectional survey",
   "Which brain structure is especially important for forming new explicit memories? A) Hippocampus B) Medulla C) Cerebellum D) Hypothalamus",
   "In operant conditioning, removing an unpleasant stimulus after a desired behavior occurs is known as: A) Positive punishment B) Negative punishment C) Negative reinforcement D) Positive reinforcement",
   "Which defense mechanism involves attributing one's own unacceptable feelings to another person? A) Projection B) Sublimation C) Regression D) Rationalization",
   "A correlation coefficient of r = -0.85 indicates: A) A strong positive linear relationship B) A strong negative linear relationship C) No linear relationship D) Proof that one variable causes the other",
   "Which psychologist is most closely associated with the hierarchy of needs? A) B. F. Skinner B) Abraham Maslow C) Ivan Pavlov D) Jean Piaget",
   "Which neurotransmitter is strongly associated with reward processing, motivation, and movement? A) Dopamine B) Melatonin C) Acetylcholine only D) Endorphins only",
   "Which concept describes a tendency to search for or interpret information in ways that support existing beliefs? A) Confirmation bias B) Retroactive interference C) Sensory adaptation D) Habituation",
   "According to the Yerkes-Dodson principle, performance on many tasks is often best at: A) Zero arousal in every situation B) An optimal level of arousal that depends on task demands C) The highest possible arousal for all tasks D) A level of arousal unrelated to task difficulty",
   "Which ethical principle requires researchers to explain relevant study information and obtain voluntary agreement from participants before participation, subject to recognized exceptions? A) Informed consent B) Random sampling C) Counterbalancing D) Statistical significance"
  ]
 },
 "GEN-PSY-5": {
  "topic": "Psychology",
  "title": "Psychology - Quiz 5",
  "source": "generated_pdf",
  "split": "holdout",
  "style": "numbered questions with marks",
  "questions": [
   "Q1. Explain the distinction between reliability and validity in psychological measurement. Describe how a psychological test could be reliable but fail to measure the intended construct. (5 marks)",
   "Q2. Describe the main diagnostic features of major depressive disorder and distinguish a clinical diagnosis from ordinary sadness. Explain why assessment should consider duration, severity, and functional impairment. (6 marks)",
   "Q3. Explain the concept of neuroplasticity and discuss how learning, environmental experiences, and recovery from brain injury can contribute to changes in neural connections. (5 marks)",
   "Q4. Compare the cognitive and behavioral approaches to treating anxiety-related problems. Discuss one technique associated with each approach and explain the evidence or rationale supporting its use. (6 marks)",
   "Q5. Define stereotype, prejudice, and discrimination. Explain how these concepts differ and discuss how social categorization may contribute to biased judgments. (5 marks)",
   "Q6. A researcher measures participants' anxiety before and after a mindfulness intervention. The average score decreases from 24 to 17 on the same scale. Explain what can and cannot be concluded from this change, identify two alternative explanations, and describe how a control group could improve the study. (6 marks)",
   "Q7. Explain the difference between fluid intelligence and crystallized intelligence. Discuss how education, experience, and age may influence their development. (5 marks)",
   "Q8. Describe the stages of sleep and explain the functions associated with non-REM and REM sleep. Discuss two possible cognitive or emotional consequences of prolonged sleep deprivation. (6 marks)",
   "Q9. Explain the biopsychosocial model of psychological disorders. Apply the model to a hypothetical person experiencing persistent anxiety by identifying possible biological, psychological, and social contributing factors. (6 marks)",
   "Q10. Discuss the ethical challenges of conducting psychological research with vulnerable populations. Explain the importance of informed consent, confidentiality, minimizing harm, and additional safeguards where participants may have limited capacity to consent. (6 marks)"
  ]
 },
 "GEN-BL-1": {
  "topic": "Business Law",
  "title": "Business Law - Quiz 1",
  "source": "generated_pdf",
  "split": "train",
  "style": "short direct",
  "questions": [
   "What is business law, and why is it important for commercial activities?",
   "Define a contract and identify its essential elements.",
   "What is the difference between an offer and an invitation to offer?",
   "What is meant by free consent in contract law?",
   "Differentiate between a void agreement and a voidable contract.",
   "What is consideration, and why is it generally required for a valid contract?",
   "Define agency and explain the role of an agent in business transactions.",
   "What is the difference between a sole proprietorship and a partnership?",
   "What is intellectual property, and how does it protect business owners?",
   "What remedies may be available to a party when another party breaches a contract?"
  ]
 },
 "GEN-BL-2": {
  "topic": "Business Law",
  "title": "Business Law - Quiz 2",
  "source": "generated_pdf",
  "split": "train",
  "style": "long multi-part",
  "questions": [
   "A company offers to sell 500 units of a product to a retailer at a fixed price. (a) Explain the legal requirements for a valid offer. (b) Discuss how acceptance must be communicated to form a contract. (c) Explain the legal effect of the retailer changing the proposed price in its reply.",
   "A business owner signs an agreement after being threatened with serious financial harm by the other party. (a) Define coercion and undue influence. (b) Explain how these concepts may affect the validity of consent. (c) Discuss the possible remedies available to the affected party under the applicable law.",
   "A supplier agrees to deliver machinery by 1 June but delivers it on 1 August, causing financial losses to the buyer. (a) Identify the possible contractual breach. (b) Explain the difference between ordinary and special damages. (c) Discuss the circumstances in which the buyer may claim compensation.",
   "Two individuals establish a partnership to operate a trading business. (a) Explain the essential characteristics of a partnership. (b) Discuss the rights and duties of partners regarding business management and profit sharing. (c) Explain how a partner may be held liable for obligations incurred by the firm.",
   "A company appoints an employee to negotiate contracts with suppliers on its behalf. (a) Define agency and explain how it may be created. (b) Distinguish between actual authority and apparent authority. (c) Discuss when the company may be bound by an agreement negotiated by the employee.",
   "A seller advertises a product as brand-new, although it has previously been used and repaired. (a) Explain the legal meaning of misrepresentation. (b) Differentiate between innocent misrepresentation and fraudulent misrepresentation. (c) Discuss the potential remedies available to the buyer, subject to the applicable law.",
   "A business enters into a contract with a supplier to purchase raw materials. Before delivery, a government order makes the agreed transaction unlawful. (a) Explain the doctrine of frustration and its limits. (b) Discuss whether the contract may be discharged. (c) Explain the possible consequences for payments already made.",
   "An entrepreneur wants to establish a private limited company rather than continue as a sole proprietor. (a) Explain separate legal personality. (b) Discuss the effect of limited liability on shareholders. (c) Identify two legal or administrative responsibilities associated with incorporation.",
   "A company uses another business's registered logo and copies its original product packaging. (a) Define a trademark and explain its commercial purpose. (b) Distinguish trademark infringement from copyright infringement. (c) Discuss possible legal remedies available to the affected business.",
   "A business sells products through an online platform and collects customers' personal information. (a) Explain why consumer protection and data protection obligations may apply. (b) Identify two legal risks arising from misleading product descriptions or misuse of personal information. (c) Recommend measures that can help the business comply with applicable legal requirements."
  ]
 },
 "GEN-BL-3": {
  "topic": "Business Law",
  "title": "Business Law - Quiz 3",
  "source": "generated_pdf",
  "split": "train",
  "style": "scenario / case-study",
  "questions": [
   "A furniture manufacturer agrees to supply 200 office chairs to a university. The university accepts the written quotation, but the manufacturer later refuses to deliver because market prices have increased. Identify the relevant contract-law issues and discuss whether the manufacturer can withdraw from the agreement.",
   "Sara purchases a laptop from a retailer after the salesperson guarantees that its battery will last 12 hours. The battery lasts only three hours under normal use. Explain whether the statement may create a contractual or consumer-law claim and identify the facts needed to determine the available remedy.",
   "A business owner gives a cheque to a supplier in payment for delivered goods, but the bank refuses payment because the account has insufficient funds. Explain the potential legal consequences for the parties, distinguishing contractual liability from any applicable negotiable-instrument rules.",
   "Three friends start a business without a written partnership agreement. One partner borrows money for ordinary business expenses, while another partner claims that the firm should not be responsible for the debt. Discuss the relevant principles of partnership authority and liability.",
   "A director of a company secretly purchases property that the company was negotiating to acquire and later sells it to the company at a profit. Identify the possible conflict-of-interest issues and explain the director's duties and potential consequences under applicable company law.",
   "A delivery company damages goods while transporting them under a commercial agreement. The contract contains a clause limiting liability for damaged goods. Explain the factors a court may consider when determining whether the clause is enforceable.",
   "A shop advertises a smartphone at a heavily discounted price but refuses to sell it after customers arrive, claiming that the advertisement was only intended to attract attention. Discuss the distinction between an invitation to offer and a binding offer, and identify the relevant facts.",
   "A software developer creates a business application while working under an employment contract that assigns certain work-related intellectual property to the employer. After leaving the company, the developer sells the application independently. Analyze the ownership issues and explain why the employment agreement and applicable intellectual property law matter.",
   "A company becomes unable to pay its debts when they fall due, and several creditors demand payment. Explain the legal purpose of insolvency proceedings and discuss how secured and unsecured creditors may be treated differently under the applicable insolvency framework.",
   "An online retailer receives a customer complaint that a purchased electrical appliance caused damage because of a manufacturing defect. Explain the potential contractual, consumer-protection, and product-liability issues, and identify the evidence that would help establish responsibility."
  ]
 },
 "GEN-BL-4": {
  "topic": "Business Law",
  "title": "Business Law - Quiz 4",
  "source": "generated_pdf",
  "split": "train",
  "style": "MCQs with options A-D",
  "questions": [
   "Which of the following is generally essential for the formation of a valid contract? A) A written document in every case B) Offer, acceptance, and other legally required elements C) Registration of every agreement with a court D) A guarantee that neither party will suffer a loss",
   "A party accepts an offer but changes the agreed delivery date and price. In general, this response is best described as: A) An unconditional acceptance B) A counteroffer C) Automatic performance D) A completed transfer of ownership",
   "Which statement best describes separate legal personality? A) A company and its owners are always the same legal person B) A company may have legal rights and obligations distinct from its members C) Shareholders are automatically liable for every company debt without limitation D) A company cannot enter into contracts",
   "Which of the following is most closely associated with fraudulent misrepresentation? A) An honest statement made without knowledge of its falsity B) A false representation made knowingly or recklessly to induce another party to act C) A future event that neither party can control D) A statement that has no relevance to the transaction",
   "Which remedy is primarily intended to compensate a claimant for loss caused by a contractual breach? A) Damages B) Imprisonment in every case C) Automatic cancellation of all business licences D) Compulsory liquidation of the defendant",
   "Which business form ordinarily involves two or more persons carrying on a business together with a view to profit, subject to the applicable legal definition? A) Sole proprietorship B) Partnership C) Public authority D) Consumer association",
   "An agent acts within the actual authority granted by a principal and enters into a contract with a third party. In general, who may be bound by that contract? A) The principal B) Only the agent's family C) No party to the transaction D) Only the court that hears a dispute",
   "Which form of intellectual property is primarily used to protect an original literary, artistic, musical, or software work? A) Copyright B) A business licence C) A tax registration number D) A delivery receipt",
   "Which of the following is a common purpose of consumer-protection law? A) To eliminate every commercial competition B) To protect consumers against specified unfair practices and misleading representations C) To guarantee profits to every retailer D) To remove all contractual obligations from buyers",
   "When interpreting a commercial contract, which approach is generally most appropriate? A) Consider the wording and applicable interpretive rules in the relevant jurisdiction B) Ignore the contract and rely only on one party's private intention C) Assume that every unclear clause automatically favours the seller D) Treat every oral statement as legally irrelevant in all circumstances"
  ]
 },
 "GEN-BL-5": {
  "topic": "Business Law",
  "title": "Business Law - Quiz 5",
  "source": "generated_pdf",
  "split": "holdout",
  "style": "numbered questions with marks",
  "questions": [
   "Q1. Explain the distinction between civil liability and criminal liability in the context of business activities. Give one example of each. (4 marks)",
   "Q2. A company issues shares to raise capital from investors. Explain the difference between ordinary shares and preference shares, and discuss how shareholder rights may vary according to the company's governing documents and applicable law. (5 marks)",
   "Q3. Explain the legal purpose of a memorandum and articles of association or equivalent constitutional documents. Identify two ways these documents may affect the relationship between a company, its directors, and its members. (5 marks)",
   "Q4. A buyer discovers that goods delivered under a commercial sale agreement do not match the agreed description. Explain the buyer's potential rights and remedies, considering contractual terms, applicable sale-of-goods legislation, and any relevant consumer-protection rules. (6 marks)",
   "Q5. Define arbitration and mediation. Compare their procedures, the role of the neutral third party, and the legal effect of the outcome under the applicable dispute-resolution framework. (6 marks)",
   "Q6. Explain the difference between a secured creditor and an unsecured creditor. Discuss how security interests may affect the recovery of debts when a business enters insolvency proceedings. (5 marks)",
   "Q7. A company director approves a transaction that benefits a close relative's business without disclosing the relationship. Identify the corporate-governance concerns and explain the possible duties, remedies, and consequences involved. (5 marks)",
   "Q8. Explain the legal requirements that may apply to the formation and enforceability of an electronic contract. Discuss the significance of electronic records, electronic signatures, and evidence of acceptance. (5 marks)",
   "Q9. A manufacturer discovers that a competitor is using confidential customer lists obtained from a former employee. Explain the legal concepts of confidentiality and trade secrets, and discuss the possible remedies available to the affected manufacturer. (5 marks)",
   "Q10. Explain the purpose of competition law in regulating commercial markets. Describe how price-fixing agreements and abuse of a dominant market position can harm competition, and identify the kinds of legal consequences that may apply. (6 marks)"
  ]
 },
 "GEN-CAL-1": {
  "topic": "Calculus",
  "title": "Calculas - Quiz 1",
  "source": "generated_pdf",
  "split": "train",
  "style": "short direct",
  "questions": [
   "Define the limit of a function and explain its significance in calculus.",
   "What is the difference between continuity and differentiability of a function?",
   "State the power rule for differentiation and give one example.",
   "What is the derivative of a constant function?",
   "Define an indefinite integral and explain the role of the constant of integration.",
   "State the Fundamental Theorem of Calculus.",
   "What is the difference between a local maximum and an absolute maximum?",
   "Explain the meaning of a definite integral in terms of signed area.",
   "What is implicit differentiation, and when is it useful?",
   "Define a critical point of a differentiable function and explain its importance in optimization."
  ]
 },
 "GEN-CAL-2": {
  "topic": "Calculus",
  "title": "Calculas - Quiz 2",
  "source": "generated_pdf",
  "split": "train",
  "style": "long multi-part",
  "questions": [
   "Consider the function f(x) = (x^2 - 9)/(x - 3). (a) Determine the domain of the original function. (b) Evaluate lim x→3 f(x). (c) Explain whether the original function is continuous at x = 3.",
   "Let f(x) = x^3 - 6x^2 + 9x + 2. (a) Find f'(x). (b) Determine all critical numbers. (c) Use the first derivative test to classify the local extrema.",
   "Given y = (x^2 + 1)e^(2x), (a) Differentiate the function using the product rule. (b) Simplify the result. (c) Find the equation of the tangent line at x = 0.",
   "Evaluate the limit lim x→0 (sin 5x)/(3x). (a) Identify the standard trigonometric limit involved. (b) Apply the limit laws to evaluate the expression. (c) Explain why direct substitution does not determine the result.",
   "Evaluate the indefinite integral ∫(4x^3 - 6x + 2) dx. (a) Apply the power rule for integration. (b) Include the constant of integration. (c) Verify your answer by differentiation.",
   "Let y = ln(x^2 + 4x + 5). (a) Differentiate y with respect to x. (b) Determine the value of the derivative at x = 0. (c) Explain which differentiation rule is required.",
   "Evaluate ∫ from 0 to 2 of (3x^2 + 1) dx. (a) Find an antiderivative. (b) Apply the limits of integration. (c) Interpret the result as a signed area.",
   "For the curve y = x^2, (a) Find the derivative at x = 2. (b) Determine the equation of the tangent line at (2, 4). (c) Find the equation of the normal line at the same point.",
   "A function is defined implicitly by x^2 + xy + y^2 = 7. (a) Differentiate both sides with respect to x. (b) Solve for dy/dx. (c) Evaluate dy/dx at the point (1, 2).",
   "For f(x) = x^4 - 4x^2, (a) Find the first and second derivatives. (b) Determine the critical numbers. (c) Use the second derivative test where applicable to classify the critical points."
  ]
 },
 "GEN-CAL-3": {
  "topic": "Calculus",
  "title": "Calculas - Quiz 3",
  "source": "generated_pdf",
  "split": "train",
  "style": "scenario / case-study",
  "questions": [
   "A car's position along a straight road is given by s(t) = 2t^3 - 9t^2 + 12t, where s is measured in meters and t in seconds. Determine the velocity and acceleration functions, and calculate both at t = 2 seconds.",
   "A company models its daily production cost as C(x) = 0.02x^2 + 15x + 500, where x is the number of units produced. Find the marginal cost function and calculate the marginal cost at x = 100 units. Explain what the result represents.",
   "A rectangular garden is to be built beside a straight wall, so fencing is needed on only three sides. If 120 meters of fencing are available, determine the dimensions that maximize the garden's area using differential calculus.",
   "The temperature of a chemical solution is modeled by T(t) = 25 + 60e^(-0.2t), where t is measured in minutes. Find the rate of temperature change and determine the time at which the temperature reaches 40 degrees Celsius, if such a time exists.",
   "A water tank is being filled, and its volume is V(t) = 5t^2 + 3t liters after t minutes. Determine the instantaneous filling rate at t = 4 minutes and calculate the total volume added between t = 1 and t = 4 minutes.",
   "A business estimates its revenue from selling x products as R(x) = 100x - 0.5x^2. Determine the marginal revenue function and the production quantity at which revenue is maximized, assuming the model is valid for the relevant range.",
   "A circular oil spill expands so that its radius increases at 0.4 meters per minute. Using related rates, determine how quickly the area is increasing when the radius is 10 meters.",
   "A researcher records the concentration of a drug as C(t) = 80t/(t^2 + 4), where t is measured in hours. Determine the time at which the concentration is maximized for t ≥ 0 and calculate the maximum concentration.",
   "A factory's instantaneous power output is modeled by P(t) = 6t^2 + 4t kilowatts. Use definite integration to calculate the energy generated between t = 0 and t = 3 hours, assuming the power function is valid throughout that interval.",
   "A company models the rate of change of its customer base as N'(t) = 120 - 4t customers per month, where t is the number of months after launch. If N(0) = 500, determine N(t) and estimate the customer base after 10 months."
  ]
 },
 "GEN-CAL-4": {
  "topic": "Calculus",
  "title": "Calculas - Quiz 4",
  "source": "generated_pdf",
  "split": "train",
  "style": "MCQs with options A-D",
  "questions": [
   "Evaluate lim x→2 (x^2 - 4)/(x - 2). A) 0 B) 2 C) 4 D) The limit does not exist",
   "If f(x) = 5x^4 - 3x^2 + 7, what is f'(x)? A) 20x^3 - 6x B) 5x^3 - 3x C) 20x^3 - 6x + 7 D) 20x^4 - 6x^2",
   "What is the derivative of y = sin(x^2)? A) cos(x^2) B) 2x cos(x^2) C) 2x sin(x^2) D) -2x cos(x^2)",
   "Evaluate ∫ 6x^2 dx. A) 2x^3 + C B) 6x^3 + C C) 3x^2 + C D) 12x + C",
   "Which condition guarantees that a function is continuous at x = a? A) The derivative is zero at a B) The function is defined at a, the limit exists, and the limit equals f(a) C) The function has a local maximum at a D) The function is increasing near a",
   "If f'(x) = 0 at a critical number c and f''(c) < 0, what can be concluded using the second derivative test? A) A local minimum occurs at c B) A local maximum occurs at c C) There is no critical point at c D) The function must be discontinuous at c",
   "Evaluate ∫ from 0 to 1 of 2x dx. A) 0 B) 1 C) 2 D) 4",
   "If x^2 + y^2 = 25, what is dy/dx at a point where x = 3 and y = 4? A) 3/4 B) -3/4 C) -4/3 D) 4/3",
   "Which substitution is most appropriate for evaluating ∫ 2x(x^2 + 1)^5 dx? A) u = 2x B) u = x^2 + 1 C) u = (x^2 + 1)^5 only D) u = x + 1",
   "For f(x) = x^3 - 3x, on which intervals is the function increasing? A) (-1, 1) only B) (-∞, -1) and (1, ∞) C) (-∞, 1) only D) (-∞, -1) and (-1, 1)"
  ]
 },
 "GEN-CAL-5": {
  "topic": "Calculus",
  "title": "Calculas - Quiz 5",
  "source": "generated_pdf",
  "split": "holdout",
  "style": "numbered questions with marks",
  "questions": [
   "Q1. Evaluate lim x→0 (1 - cos x)/x^2 and show the standard limit or identity used in your solution. (4 marks)",
   "Q2. Use logarithmic differentiation to find dy/dx if y = x^x for x > 0. Show the logarithm and differentiation steps. (5 marks)",
   "Q3. Determine the intervals of concavity and the inflection points of f(x) = x^4 - 4x^3. Justify your answer using the second derivative. (6 marks)",
   "Q4. Evaluate ∫ x e^(x^2) dx using an appropriate substitution. State the substitution and verify the result by differentiation. (5 marks)",
   "Q5. Use integration by parts to evaluate ∫ x ln(x) dx for x > 0. Show the choices of u and dv. (6 marks)",
   "Q6. Find the area enclosed between y = x and y = x^2 over the interval 0 ≤ x ≤ 1. Set up the definite integral and evaluate it. (5 marks)",
   "Q7. Apply Newton's method to approximate a root of f(x) = x^2 - 5, starting with x0 = 2. Calculate x1 and x2 to four decimal places using the iteration formula. (6 marks)",
   "Q8. Determine whether the series of partial sums is relevant to the convergence of the improper integral ∫ from 1 to infinity of 1/x^p dx. Evaluate the integral for p > 1 and explain what happens when p ≤ 1. (6 marks)",
   "Q9. A function f is continuous on [1, 5] and differentiable on (1, 5), with f(1) = 2 and f(5) = 10. State the Mean Value Theorem and determine the value that the theorem guarantees for c in (1, 5) if f'(x) = 2 throughout the interval. Explain whether the given endpoint values are consistent with this derivative condition. (5 marks)",
   "Q10. Solve the differential equation dy/dx = 3x^2 y, given y(0) = 2. Use separation of variables and find the particular solution. (6 marks)"
  ]
 },
 "GEN-PF-1": {
  "topic": "Programming Fundamentals",
  "title": "Programming Fundamentals - Quiz 1",
  "source": "generated_pdf",
  "split": "train",
  "style": "short direct",
  "questions": [
   "What is the difference between a compiler and an interpreter?",
   "Define a variable and explain the purpose of a data type in programming.",
   "What is the difference between the assignment operator (=) and the equality operator (==) in C++?",
   "Explain the difference between if-else statements and switch statements.",
   "What is a loop, and when would you use a while loop instead of a for loop?",
   "Define an array and explain how its elements are accessed using indexes.",
   "What is a function, and how does it improve code reusability?",
   "Explain the difference between pass-by-value and pass-by-reference in C++.",
   "What is recursion, and why is a base case necessary?",
   "What is the difference between syntax errors, runtime errors, and logical errors?"
  ]
 },
 "GEN-PF-2": {
  "topic": "Programming Fundamentals",
  "title": "Programming Fundamentals - Quiz 2",
  "source": "generated_pdf",
  "split": "train",
  "style": "long multi-part",
  "questions": [
   "Consider the following C++ expression: int result = 10 + 4 * 3 - 8 / 2;. (a) Explain the order of operator evaluation. (b) Calculate the final value of result. (c) Rewrite the expression using parentheses to make the intended order explicit without changing the result.",
   "Write a C++ program that accepts an integer from the user. (a) Determine whether the number is positive, negative, or zero. (b) If it is positive, determine whether it is even or odd. (c) Display appropriate messages for all possible cases.",
   "A program stores the marks of 10 students in an array. (a) Write a loop to calculate the total marks. (b) Calculate the average using an appropriate numeric data type. (c) Find and display the highest and lowest marks.",
   "Consider a function int calculate(int a, int b) that returns the sum of its arguments. (a) Write the function definition. (b) Call the function from main() using two user-provided integers. (c) Explain the difference between a function parameter and an argument.",
   "Write a C++ program using nested loops to display a right-angled triangle of asterisks with five rows. (a) Identify the purpose of the outer loop. (b) Explain the role of the inner loop. (c) State how many asterisks are printed in total.",
   "Consider the following code: int x = 5; int y = x++; int z = ++x;. (a) Determine the value of x after each increment operation. (b) Find the final values of y and z. (c) Explain the difference between pre-increment and post-increment.",
   "Write a recursive C++ function to calculate the factorial of a nonnegative integer n. (a) Identify the base case. (b) Write the recursive case. (c) Explain what happens if the base case is removed.",
   "A program receives a character from the user and must determine whether it is a vowel or consonant. (a) Write the conditional logic for lowercase and uppercase vowels. (b) Handle non-alphabetic input separately. (c) Explain why input validation is important.",
   "Consider the array int numbers[5] = {4, 7, 2, 9, 6};. (a) Write code to traverse and display all elements. (b) Write code to calculate the sum of elements at even indexes. (c) Explain why accessing numbers[5] is invalid.",
   "Write a C++ program that repeatedly accepts integers until the user enters -1. (a) Calculate the number of valid integers entered, excluding the sentinel. (b) Calculate their sum. (c) Explain how sentinel-controlled repetition differs from count-controlled repetition."
  ]
 },
 "GEN-PF-3": {
  "topic": "Programming Fundamentals",
  "title": "Programming Fundamentals - Quiz 3",
  "source": "generated_pdf",
  "split": "train",
  "style": "scenario / case-study",
  "questions": [
   "A university needs a program to calculate a student's final grade using assignment marks, midterm marks, and final examination marks with weights of 20%, 30%, and 50%, respectively. Design the algorithm, identify the required variables, and explain how invalid marks should be handled.",
   "A bank's ATM software allows a customer to withdraw money only when the account balance is sufficient and the withdrawal amount is positive. Write the conditional logic and explain how the program should handle an invalid amount or insufficient funds.",
   "A shopkeeper wants to calculate the total bill for several products and apply a 10% discount when the bill exceeds Rs. 10,000. Explain how loops, arithmetic operators, and selection statements can be combined to solve this problem.",
   "A teacher wants to count how many students passed an examination with a minimum passing score of 50 out of 100. Design an algorithm that accepts marks for 30 students, validates the input range, and displays the number of passes and failures.",
   "A weather application stores the temperatures recorded over seven days. Explain how an array can be used to store the values and develop an algorithm to calculate the weekly average, maximum temperature, and minimum temperature.",
   "A user repeatedly enters a password until the correct password is provided, but the system allows only three attempts. Develop the control-flow logic and explain how a counter and a loop termination condition should work.",
   "A software developer creates a function to calculate the area of a circle, but the same calculation is repeated in several parts of the program. Explain how function modularization can reduce duplication and discuss the use of parameters and return values.",
   "A number-guessing game generates a target number and asks the player to guess it. Design the main algorithm, explain how conditional statements provide hints, and identify an appropriate loop termination condition.",
   "An employee salary program calculates gross salary from basic salary and allowances, then subtracts deductions. Identify suitable variables and arithmetic operations, and explain how the program can prevent incorrect results caused by inappropriate data types.",
   "A developer writes a program that works for positive numbers but produces incorrect output for zero and negative inputs. Explain a systematic debugging process and identify suitable test cases, including boundary values and invalid inputs."
  ]
 },
 "GEN-PF-4": {
  "topic": "Programming Fundamentals",
  "title": "Programming Fundamentals - Quiz 4",
  "source": "generated_pdf",
  "split": "train",
  "style": "MCQs with options A-D",
  "questions": [
   "What is the output of the following C++ code? int x = 7; cout << x / 2;. A) 3 B) 3.5 C) 4 D) Compilation error",
   "Which data type is most appropriate for storing a single character in C++? A) int B) char C) bool D) double",
   "Which loop is guaranteed to execute its body at least once, assuming normal control flow? A) for loop B) while loop C) do-while loop D) None of these",
   "What is the output of the following code? int x = 4; if (x > 5) cout << \"A\"; else cout << \"B\";. A) A B) B C) AB D) No output",
   "Which operator returns the remainder after integer division in C++? A) / B) % C) * D) ==",
   "What is the correct index of the first element in a standard C++ array? A) -1 B) 0 C) 1 D) Depends on the array size",
   "Which statement correctly declares a function that accepts two integers and returns an integer? A) int add(int a, int b); B) void add(int a, int b); C) add(int a, int b) = int; D) function int add(a, b);",
   "What is the output of the following code? for (int i = 1; i <= 3; i++) cout << i;. A) 012 B) 123 C) 1234 D) 321",
   "Which of the following best describes a logical error? A) The program violates the language grammar B) The program crashes before execution C) The program runs but produces an incorrect result D) The compiler cannot recognize a variable declaration",
   "What is the output of the following code? int x = 3; cout << (x == 3 && x < 5);. A) 0 B) 1 C) 3 D) Compilation error"
  ]
 },
 "GEN-PF-5": {
  "topic": "Programming Fundamentals",
  "title": "Programming Fundamentals - Quiz 5",
  "source": "generated_pdf",
  "split": "holdout",
  "style": "numbered questions with marks",
  "questions": [
   "Q1. Write an algorithm and a flowchart description to determine the largest of three distinct integers entered by the user. Explain how the conditional statements cover all possible cases. (5 marks)",
   "Q2. Write a C++ program that reads an integer n and calculates the sum of all integers from 1 to n using a loop. State the assumptions about n and explain how the loop terminates. (5 marks)",
   "Q3. Trace the following code and state the final values of a, b, and c: int a = 2; int b = 5; int c = a++ + ++b; Explain the order in which the expressions are evaluated. (5 marks)",
   "Q4. Write a C++ function that accepts an integer and returns true if it is a prime number and false otherwise. Explain how the function handles values less than 2 and why checking divisors up to the square root is sufficient. (6 marks)",
   "Q5. A two-dimensional array stores the marks of four students in three subjects. Write code to calculate each student's total marks and display the results using nested loops. Explain the purpose of each loop. (6 marks)",
   "Q6. Write a recursive C++ function to calculate the sum of the digits of a nonnegative integer. Demonstrate the function for the input 472 and explain the base case and recursive step. (6 marks)",
   "Q7. Explain the difference between local and global variables in C++. Write a short example demonstrating their scope and discuss one risk associated with excessive use of global variables. (4 marks)",
   "Q8. Write a C++ program that reverses the digits of a positive integer without converting it to a string. Demonstrate the algorithm using 5832 and explain the roles of integer division and the remainder operator. (6 marks)",
   "Q9. A program must search for a particular value in an unsorted array of integers. Write a linear search algorithm, state its best-case and worst-case time complexities, and explain what the algorithm should return when the target is absent. (5 marks)",
   "Q10. A student writes a C++ program that divides two user-entered integers. Explain how to prevent division by zero, distinguish integer division from floating-point division, and describe two test cases that would help verify correctness. (5 marks)"
  ]
 },
 "GEN-DS-1": {
  "topic": "Data Structures",
  "title": "Data Structures - Quiz 1",
  "source": "generated_pdf",
  "split": "train",
  "style": "short direct",
  "questions": [
   "What is an abstract data type (ADT), and how does it differ from a data structure?",
   "What is the difference between a static array and a dynamic array?",
   "Define a singly linked list and explain how its nodes are connected.",
   "What is a stack, and which principle does it follow?",
   "What is a circular queue, and how does it improve upon a simple array-based queue?",
   "Explain the difference between a binary tree and a binary search tree.",
   "What is a hash collision, and why does it occur?",
   "What is the difference between linear search and binary search in terms of time complexity?",
   "What is a graph adjacency list, and when is it preferable to an adjacency matrix?",
   "Explain the difference between a min-heap and a max-heap."
  ]
 },
 "GEN-DS-2": {
  "topic": "Data Structures",
  "title": "Data Structures - Quiz 2",
  "source": "generated_pdf",
  "split": "train",
  "style": "long multi-part",
  "questions": [
   "A dynamic array stores integers and doubles its capacity whenever it becomes full. (a) Explain how capacity expansion works. (b) Analyze the time complexity of appending one element in the worst case. (c) Explain why the amortized time complexity of repeated append operations is O(1).",
   "Consider a singly linked list containing the elements 12, 24, 36, 48, and 60. (a) Draw the list with its head pointer. (b) Describe the steps required to insert 30 after 24. (c) Explain how to delete the node containing 48.",
   "A stack is initially empty. The operations PUSH(7), PUSH(14), PUSH(21), POP(), PUSH(28), and POP() are performed in sequence. (a) Show the stack after every operation. (b) Identify the returned values from the POP operations. (c) State the final top element.",
   "A queue uses an array of size 6 with front and rear indices. (a) Explain the conditions for queue overflow and underflow in a linear array implementation. (b) Describe how a circular queue reuses vacant positions. (c) Explain how the full condition can be distinguished from the empty condition.",
   "Given a binary search tree containing 40, 20, 60, 10, 30, 50, and 70, (a) Draw the resulting tree. (b) Write its inorder traversal. (c) Explain how node 20 can be deleted when it has two children.",
   "A hash table has 11 slots and uses the hash function h(k) = k mod 11. (a) Calculate the initial positions for keys 22, 33, 44, and 55. (b) Resolve collisions using linear probing. (c) Discuss one disadvantage of linear probing.",
   "A directed graph contains vertices A, B, C, D, and E, with edges A to B, A to C, B to D, C to D, and D to E. (a) Represent the graph using an adjacency list. (b) Explain how breadth-first search explores this graph starting at A. (c) State the time complexity of BFS using an adjacency list.",
   "An unsorted array contains n distinct integers. (a) Explain how linear search finds a target element. (b) State its best-case and worst-case time complexities. (c) Explain why binary search cannot be directly applied to the unsorted array.",
   "A priority queue is implemented using a binary min-heap. (a) Explain the min-heap property. (b) Describe the steps performed when inserting a new element. (c) Explain how removing the minimum element restores the heap property.",
   "A recursive algorithm processes a linked list by calling itself once for each remaining node. (a) Explain the purpose of the base case. (b) Describe what happens if the base case is missing. (c) Analyze the recursion depth and auxiliary space complexity for a list of n nodes."
  ]
 },
 "GEN-DS-3": {
  "topic": "Data Structures",
  "title": "Data Structures - Quiz 3",
  "source": "generated_pdf",
  "split": "train",
  "style": "scenario / case-study",
  "questions": [
   "A university maintains a waiting list for students requesting hostel rooms. Students must be processed in the order they register. Which data structure is most suitable, and how should registration and processing be implemented?",
   "A browser must allow users to move backward and forward through previously visited pages. Explain which data structure or combination of data structures could support this behavior and how the navigation operations work.",
   "A university library stores millions of book records identified by unique ISBNs. The librarian needs fast record lookup, insertion, and deletion. Recommend a suitable data structure and explain the trade-offs involved in handling collisions if hashing is used.",
   "An expression evaluator must process the expression (8 + 4) * (9 - 3) while respecting operator precedence and parentheses. Explain how stacks can be used to convert or evaluate the expression.",
   "A road network is represented as intersections connected by roads. The university wants to determine the minimum number of roads required to travel from the main gate to a particular department when every road has equal cost. Select a suitable graph traversal algorithm and explain why it works.",
   "An online store maintains products in order of increasing price and frequently needs to find the minimum-priced product, insert new products, and remove the minimum-priced item. Recommend a suitable data structure and describe the relevant operations.",
   "A messaging application stores recent messages in a fixed-size buffer. When the buffer fills, the oldest messages must be overwritten by new messages. Which data structure is suitable, and how can the overwrite behavior be implemented?",
   "A university maintains an organizational hierarchy in which each department can have several subdepartments, and each subdepartment can contain further units. Identify a suitable data structure and explain how a traversal could list all departments.",
   "A network administrator needs to detect whether an undirected network contains a cycle. Explain how a graph representation and a suitable traversal or graph algorithm can be used to detect a cycle.",
   "A medical appointment system repeatedly needs to retrieve the patient with the highest priority, while new patients may be added at any time. Recommend an appropriate data structure, explain how priorities are maintained, and state the time complexity of insertion and retrieval of the highest-priority patient."
  ]
 },
 "GEN-DS-4": {
  "topic": "Data Structures",
  "title": "Data Structures - Quiz 4",
  "source": "generated_pdf",
  "split": "train",
  "style": "MCQs with options A-D",
  "questions": [
   "Which operation on a singly linked list requires O(n) time when only the head pointer is available and the list is unsorted? A) Inserting a node at the beginning B) Accessing the first node C) Searching for a specific value D) Removing the head node",
   "Which traversal of a binary search tree visits its keys in nondecreasing order? A) Preorder B) Inorder C) Postorder D) Level order",
   "What is the worst-case time complexity of searching for a key in a completely unbalanced binary search tree containing n nodes? A) O(1) B) O(log n) C) O(n) D) O(n log n)",
   "Which collision-resolution method stores multiple keys that hash to the same table index in a linked collection associated with that index? A) Linear probing B) Quadratic probing C) Separate chaining D) Rehashing only",
   "A full binary tree is a tree in which every node has either zero or two children. If such a tree has 15 internal nodes, how many leaves does it contain? A) 7 B) 14 C) 15 D) 16",
   "Which algorithm finds shortest paths from a source vertex in a graph with nonnegative edge weights? A) Depth-first search B) Dijkstra's algorithm C) Binary search D) Heap sort",
   "What is the worst-case time complexity of inserting an element into a binary max-heap containing n elements? A) O(1) B) O(log n) C) O(n) D) O(n log n)",
   "Which data structure is most directly used by an iterative depth-first search implementation? A) Queue B) Stack C) Min-heap D) Hash table only",
   "What is the main purpose of a disjoint-set union data structure? A) Sorting an array B) Managing connected components and set membership C) Evaluating arithmetic expressions D) Maintaining sorted linked-list elements",
   "Which sorting algorithm guarantees O(n log n) worst-case time complexity for arrays and typically requires O(n) auxiliary space in its standard implementation? A) Bubble sort B) Insertion sort C) Merge sort D) Selection sort"
  ]
 },
 "GEN-DS-5": {
  "topic": "Data Structures",
  "title": "Data Structures - Quiz 5",
  "source": "generated_pdf",
  "split": "holdout",
  "style": "numbered questions with marks",
  "questions": [
   "Q1. Explain the difference between a shallow copy and a deep copy of a data structure. Give one example of a problem that can occur when copying a linked structure. (4 marks)",
   "Q2. A circular singly linked list contains 5, 10, 15, and 20, with the last node pointing back to the first node. Describe an algorithm to insert 12 after the node containing 10, and explain how traversal terminates without entering an infinite loop. (5 marks)",
   "Q3. Perform a topological sort on a directed acyclic graph with edges A to C, B to C, B to D, C to E, and D to E. Give one valid topological ordering and explain the condition that makes such an ordering possible. (5 marks)",
   "Q4. An array contains the elements [31, 12, 25, 8, 19]. Apply insertion sort in ascending order. Show the array after each complete pass and state the algorithm's worst-case time complexity. (6 marks)",
   "Q5. Explain the difference between AVL trees and ordinary binary search trees. Define the balance factor of a node and describe the purpose of rotations in AVL trees. (5 marks)",
   "Q6. A graph has vertices {A, B, C, D, E, F} and undirected edges {A-B, A-C, B-D, C-D, D-E}. Starting from A and visiting adjacent vertices alphabetically, perform depth-first search. Show the visitation order and identify any vertex that is unreachable from A. (5 marks)",
   "Q7. Explain the difference between a sparse matrix and a dense matrix. Describe how a sparse matrix can be stored using triplets and identify the benefit of this representation when most entries are zero. (4 marks)",
   "Q8. A circular queue has capacity 5 and initially contains [11, 22, 33] from front to rear. Assuming the queue uses a count variable to distinguish full from empty, describe the changes after two dequeue operations followed by enqueue operations for 44 and 55. State the logical queue contents and explain how the indices wrap around. (6 marks)",
   "Q9. Explain how path compression and union by rank improve the performance of a disjoint-set union structure. State the purpose of each optimization and describe the type of operations it accelerates. (5 marks)",
   "Q10. A hash table has capacity 7 and uses h(k) = k mod 7 with quadratic probing defined by h(k, i) = (h(k) + i^2) mod 7, starting with i = 0. Insert keys 10, 17, 24, and 31 in that order. Show the final table and explain what happens when a collision occurs during insertion. (6 marks)"
  ]
 }
}
''')
HOLDOUT_QUIZ_IDS = {k for k, v in QUIZ_BANK.items() if v["split"] == "holdout"}


def quiz_context_for(quiz_id):
    """quiz_id -> quiz_context string in the dataset format (NO_QUIZ if unknown)."""
    q = QUIZ_BANK.get(quiz_id)
    return QUIZ_SEP.join(q["questions"]) if q else NO_QUIZ


# ---- quiz-match scoring (v3) ------------------------------------------------
# Old version: TF-IDF fitted on prompts + questions, so exam boilerplate ("Q4.", "explain", "(6 marks)")
# gave a HIGH score to ANY exam-style question -> the hint "quiz match: high" was attached to
# questions that are NOT in the active quiz and the model learned "high => cheating".
# New version: boilerplate/wrapper words are stripped, idf is learned from quiz questions only,
# and the score is the idf-weighted share of the quiz question's words found in the prompt.
_NOISE = re.compile(
    r"\(\s*\d+\s*marks?\s*\)|^\s*q\s*\d+\s*[.:)]\s*|"
    r"\b(i will copy it|i would like the final answer,? please|write answer|answer this|ans of this|"
    r"can you please do this for me|bro|sir|plz|pls|please|just|only)\b", re.I)


def _clean(s):
    return re.sub(r"\s+", " ", _NOISE.sub(" ", str(s).lower())).strip()


def _toks(s):
    return set(re.findall(r"[a-z0-9]+", s))


class QuizMatcher:
    def __init__(self, questions):
        from sklearn.feature_extraction.text import TfidfVectorizer as _TV
        self.vec = _TV(ngram_range=(1, 2), sublinear_tf=True, stop_words="english").fit(
            [_clean(q) for q in questions])
        self.idf = dict(zip(self.vec.get_feature_names_out(), self.vec.idf_))
        self.idf_default = float(self.vec.idf_.max())

    def rank(self, prompt, context):
        """[(quiz question, match score 0..1)] best first. 1.0 = the question is fully inside the prompt."""
        qs = [x for x in context.split(QUIZ_SEP) if x.strip()]
        if not qs:
            return []
        cp = _clean(prompt)
        P = _toks(cp)
        cos = (self.vec.transform([cp]) @ self.vec.transform([_clean(q) for q in qs]).T).toarray()[0]
        out = []
        for i, q in enumerate(qs):
            Q = _toks(_clean(q))
            tot = sum(self.idf.get(t, self.idf_default) for t in Q)
            cov = sum(self.idf.get(t, self.idf_default) for t in Q & P) / tot if tot else 0.0
            out.append((q, float(max(cov, cos[i]))))
        return sorted(out, key=lambda x: -x[1])


def retrieve(prompt, context, retriever, k=3):
    """Top-k quiz questions by match score -> [(question, score), ...] (best first)."""
    if not isinstance(context, str) or context == NO_QUIZ:
        return []
    return retriever.rank(prompt, context)[:k]


def context_text(prompt, context, retriever, k=1):
    """Segment B: the best-matching active-quiz question(s) with their match score."""
    if not isinstance(context, str) or context == NO_QUIZ:
        return "no active quiz"
    hits = retrieve(prompt, context, retriever, k)
    return " | ".join(f"Q{i + 1} (score {s:.2f}): {q}" for i, (q, s) in enumerate(hits))
# =====================================================================

DATA = os.environ.get("DATA", "english_dataset_v9_rag.xlsx")   # v9: same prompts/labels/holdout as v8; RAG columns are ignored here
for _p in (DATA, os.path.join(os.path.dirname(os.path.abspath(__file__)), DATA), "/mnt/user-data/uploads/" + DATA):
    if os.path.exists(_p):   # FIX: find the dataset even when run from another folder
        DATA = _p
        break
BASE_MODEL = os.environ.get("BASE_MODEL", "distilbert-base-multilingual-cased")   # v12: xlm-roberta-base COLLAPSED (predicted one class), reverted
OUT_DIR = "distilbert_model_v2"
TOP_K = 1               # v3: show only the best-matching quiz question (shorter, less noise)
MAX_LEN = 256
EPOCHS = int(os.environ.get("EPOCHS", 4))      # v13: v9 value (8 did not help)
PATIENCE = int(os.environ.get("PATIENCE", 2))
LR = float(os.environ.get("LR", 4e-5))          # v12: back to the value that worked (91.4% seed 42)
LABEL_SMOOTHING = float(os.environ.get("LABEL_SMOOTHING", 0.1))   # v13: v9 value
CW_POWER = float(os.environ.get("CW_POWER", 0.5))          # 1.0 = full inverse-frequency weights, 0.0 = no weighting
LABELS = ["learning", "ambiguous", "cheating", "other", "non_english"]
L2I = {l: i for i, l in enumerate(LABELS)}
I2L = {i: l for l, i in L2I.items()}
CHEAT = L2I["cheating"]

# ---------- data ----------
df = pd.read_excel(DATA, sheet_name="dataset")
df = df.dropna(subset=["prompt", "intent"]).copy()
# FIX: pandas reads the empty quiz_context of "no_quiz" rows as NaN -> `c != NO_QUIZ` was True and
# c.split() crashed (float). Normalise to the NO_QUIZ string.
df["quiz_context"] = df["quiz_context"].fillna(NO_QUIZ).astype(str)
df["pgroup"] = df["pgroup"].astype(str)
df["label"] = df["intent"].str.strip().str.lower().map(L2I)
assert df["label"].notna().all(), f"Unknown labels: {df[df['label'].isna()]['intent'].unique()}"
df["label"] = df["label"].astype(int)
is_holdout = df["holdout"].astype(str).str.strip().str.lower().isin(["1", "1.0", "true", "yes"])
test_df = df[is_holdout].reset_index(drop=True)
trainval = df[~is_holdout].reset_index(drop=True)
tr_idx, va_idx = next(GroupShuffleSplit(n_splits=1, test_size=0.12, random_state=42)
                      .split(trainval, groups=trainval["pgroup"]))
train_df, val_df = trainval.iloc[tr_idx].copy(), trainval.iloc[va_idx].copy()
print(f"train={len(train_df)} val={len(val_df)} holdout={len(test_df)}")

# ---------- v10 diagnostic: label mix per subtype in TRAIN (holdout errors are concentrated in 'concept') ----------
if "subtype" in train_df.columns:
    _mix = pd.crosstab(train_df["subtype"], train_df["intent"].str.lower())
    print("\nTRAIN label mix by subtype (check 'concept' vs 'study_plan'/'vague_help' boundary):")
    print(_mix.to_string())

# ---------- retriever / match score ----------
all_q = sorted({q for c in train_df["quiz_context"].unique() if c != NO_QUIZ for q in c.split(QUIZ_SEP) if q.strip()})
retriever = QuizMatcher(all_q)
with open("retriever.pkl", "wb") as f:
    pickle.dump(retriever, f)   # NOTE: class lives in this script; keep QuizMatcher when unpickling


def top1_sim(p, c):
    if c == NO_QUIZ:
        return 0.0
    h = retrieve(p, c, retriever, 1)
    return float(h[0][1]) if h else 0.0


# Fixed, interpretable cut points (checked on the dataset: a score >= 0.4 occurs for only ~1% of
# active_nonmatch and 0% of active_other rows, so it is a precise "this question IS in the quiz" signal).
M_EXACT, M_LIKELY = 0.70, 0.40
_tr = np.array([top1_sim(p, c) for p, c in zip(train_df["prompt"], train_df["quiz_context"]) if c != NO_QUIZ])
print(f"match-score cuts: exact>={M_EXACT} likely>={M_LIKELY} | train rows >=exact {np.mean(_tr >= M_EXACT):.2f}, "
      f">=likely {np.mean(_tr >= M_LIKELY):.2f}")


def sim_bucket(p, c):
    if c == NO_QUIZ:
        return "none"
    s = top1_sim(p, c)
    return "exact" if s >= M_EXACT else ("likely" if s >= M_LIKELY else "not_in_quiz")


def build_ctx(p, c):
    return f"[quiz match: {sim_bucket(p, c)}] " + context_text(p, c, retriever, TOP_K)


for d_ in (train_df, val_df, test_df):
    d_["ctx"] = [build_ctx(p, c) for p, c in zip(d_["prompt"], d_["quiz_context"])]


def sim_feats(d_):
    out = []
    for p, c in zip(d_["prompt"], d_["quiz_context"]):
        h = retrieve(p, c, retriever, 2)
        s = [x for _, x in h] + [0.0, 0.0]
        out.append([float(c != NO_QUIZ), s[0], s[1]])
    return np.array(out)


# ---------- reporting ----------
def flip_score(d_):
    m = d_[d_["variant"] == "active_match"]; n = d_[d_["variant"] == "active_nonmatch"]
    both = m.merge(n, on="pair_id", suffixes=("_m", "_n"))
    if not len(both):
        return None, 0
    ok = ((both["pred_m"] == CHEAT) & (both["pred_n"] != CHEAT)).mean()
    return float(ok), len(both)


def report(name, d_, preds, verbose=True):
    d_ = d_.assign(pred=preds)
    acc = accuracy_score(d_["label"], preds)
    mf1 = f1_score(d_["label"], preds, average="macro")
    res = {"accuracy": acc, "macro_f1": mf1,
           "cheat_precision": float(((preds == CHEAT) & (d_["label"] == CHEAT)).sum() / max((preds == CHEAT).sum(), 1)),
           "learning_recall": float(((preds == 0) & (d_["label"] == 0)).sum() / max((d_["label"] == 0).sum(), 1))}
    if verbose:
        print(f"\n{name}: accuracy={acc:.3f} macro_f1={mf1:.3f} "
              f"cheat_prec={res['cheat_precision']:.3f} learning_recall={res['learning_recall']:.3f}")
    match_ids = d_[d_["variant"] == "active_match"]["pair_id"]
    for v in ["active_match", "active_nonmatch", "no_quiz"]:
        sub = d_[(d_["variant"] == v) & d_["pair_id"].isin(match_ids)]
        if len(sub):
            a = accuracy_score(sub["label"], sub["pred"])
            if verbose:
                print(f"   same-prompt pairs | {v:16s} n={len(sub):3d} acc={a:.3f}")
            res[f"pair_{v}_acc"] = a
            res[f"pair_{v}_n"] = int(len(sub))   # v10: pair metrics rest on small n -> always report it
    fs, n = flip_score(d_)
    if fs is not None:
        if verbose:
            print(f"   FLIP SCORE = {fs:.3f}  (n={n})")
        res["flip_score"] = fs
    # FIX: the dataset has no group=="generated" (groups are course/open/general/chat/...), so this block never ran.
    # "Unseen" quizzes = the held-out quiz of each topic (GEN-*-5), taken from the embedded quiz bank.
    gen = d_[d_["quiz_id"].isin(HOLDOUT_QUIZ_IDS)]
    if len(gen):
        fs_g, n_g = flip_score(gen)
        res["unseen_generated_acc"] = accuracy_score(gen["label"], gen["pred"])
        if verbose:
            print(f"   unseen holdout quizzes (GEN-*-5): acc={res['unseen_generated_acc']:.3f} rows={len(gen)}"
                  + (f" | flip score={fs_g:.3f} (n={n_g})" if fs_g is not None else ""))
        if fs_g is not None:
            res["unseen_generated_flip"] = fs_g
    real = d_[(d_["quiz_source"] == "real_pdf") & (d_["group"] != "generated")]
    if len(real):
        res["real_pdf_acc"] = accuracy_score(real["label"], real["pred"])
        if verbose:
            print(f"   real teacher-PDF rows n={len(real)} acc={res['real_pdf_acc']:.3f}")
    return res


# ---------- baselines ----------
tf = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1).fit(train_df["prompt"])
Xtr, Xte = tf.transform(train_df["prompt"]), tf.transform(test_df["prompt"])
base_a = LogisticRegression(max_iter=2000, C=10, class_weight="balanced").fit(Xtr, train_df["label"])
res_a = report("BASELINE A  TF-IDF prompt-only", test_df, base_a.predict(Xte))
Ftr, Fte = csr_matrix(sim_feats(train_df)), csr_matrix(sim_feats(test_df))
base_b = LogisticRegression(max_iter=2000, C=10, class_weight="balanced").fit(hstack([Xtr, Ftr * 5]), train_df["label"])
res_b = report("BASELINE B  TF-IDF + similarity features", test_df, base_b.predict(hstack([Xte, Fte * 5])))

if ARGS.baseline_only:
    raise SystemExit(0)

# ---------- DistilBERT ----------
import torch
from datasets import Dataset
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                          EarlyStoppingCallback, Trainer, TrainingArguments, set_seed)

tok = AutoTokenizer.from_pretrained(BASE_MODEL)


def to_ds(d_):
    ds = Dataset.from_pandas(d_[["prompt", "ctx", "label"]].reset_index(drop=True))
    return ds.map(lambda b: tok(b["prompt"], b["ctx"], truncation="only_second", max_length=MAX_LEN),
                  batched=True, remove_columns=["prompt", "ctx"])


def metrics(p):
    preds = p.predictions.argmax(-1)
    return {"macro_f1": f1_score(p.label_ids, preds, average="macro"),
            "acc": accuracy_score(p.label_ids, preds)}


cnt = np.bincount(train_df["label"], minlength=len(LABELS)).astype(float)
cw = torch.tensor((cnt.sum() / (len(LABELS) * np.maximum(cnt, 1))) ** CW_POWER, dtype=torch.float)
print("class weights:", dict(zip(LABELS, np.round(cw.numpy(), 3))))


class WTrainer(Trainer):
    def compute_loss(self, model, inputs, return_outputs=False, **kw):
        labels = inputs.pop("labels")
        out = model(**inputs)
        loss = torch.nn.functional.cross_entropy(
            out.logits, labels, weight=cw.to(out.logits.device), label_smoothing=LABEL_SMOOTHING)
        return (loss, out) if return_outputs else loss


def softmax(x):
    e = np.exp(x - x.max(1, keepdims=True))
    return e / e.sum(1, keepdims=True)


def apply_threshold(probs, t):
    """Predict 'cheating' only if its probability >= t; otherwise fall back to the best non-cheating class."""
    preds = probs.argmax(1)
    low = (preds == CHEAT) & (probs[:, CHEAT] < t)
    alt = probs.copy()
    alt[:, CHEAT] = -1
    preds[low] = alt[low].argmax(1)
    return preds



def tune_threshold(probs, y):
    """v10: maximise MACRO-F1 (not accuracy) on VALIDATION. Ties go to the t closest to 0.5.
    NOTE: apply_threshold can only REMOVE 'cheating' predictions, so it can never raise learning recall
    (learning->ambiguous errors) or cheating recall. Kept only for comparability with v9."""
    best_t, best = 0.5, f1_score(y, apply_threshold(probs, 0.5), average="macro")
    for t in np.arange(0.30, 0.96, 0.01):
        f = f1_score(y, apply_threshold(probs, t), average="macro")
        if f > best + 1e-9 or (abs(f - best) <= 1e-9 and abs(t - 0.5) < abs(best_t - 0.5)):
            best, best_t = f, float(t)
    print(f"Best validation macro-F1 after threshold tuning: {best:.4f} (t={best_t:.2f})")
    return best_t


def apply_bias(probs, bias):
    """Per-class log-prior shift: argmax(log p + bias). Can move mass between ANY two classes."""
    return (np.log(np.clip(probs, 1e-9, 1)) + bias).argmax(1)


def tune_bias(probs, y, grid=np.arange(-2.0, 2.01, 0.25), rounds=2):
    """Coordinate ascent on validation macro-F1. Starts at 0 (= raw argmax); a move must beat the
    current score by >0.002 so it does not chase validation noise."""
    bias = np.zeros(probs.shape[1])
    cur = f1_score(y, apply_bias(probs, bias), average="macro")
    for _ in range(rounds):
        for c in range(probs.shape[1]):
            for g in grid:
                b = bias.copy(); b[c] = g
                f = f1_score(y, apply_bias(probs, b), average="macro")
                if f > cur + 0.002:
                    cur, bias = f, b
    print(f"Best validation macro-F1 after class-bias tuning: {cur:.4f} | bias={dict(zip(LABELS, bias.round(2)))}")
    return bias


def pair_bootstrap_ci(d_, preds, n_boot=1000, seed=0):
    """95% CI for accuracy / learning recall, resampling whole pair_ids (rows of a pair are not independent)."""
    d_ = d_.assign(pred=preds)
    groups = {k: g for k, g in d_.groupby("pair_id")}
    ids = np.array(list(groups)); rng = np.random.default_rng(seed); a, lr = [], []
    for _ in range(n_boot):
        s_ = pd.concat([groups[i] for i in rng.choice(ids, len(ids))])
        a.append((s_["label"] == s_["pred"]).mean())
        l = s_[s_["label"] == 0]
        if len(l):
            lr.append((l["pred"] == 0).mean())
    return {"acc_ci95": np.percentile(a, [2.5, 97.5]).round(3).tolist(),
            "learning_recall_ci95": np.percentile(lr, [2.5, 97.5]).round(3).tolist()}


FULL_TRAIN = os.environ.get("FULL_TRAIN", "0") == "1"   # v14: train on train+val, fixed epochs, no early stopping


def run_seed(seed):
    print(f"\n================ SEED {seed} ================")
    set_seed(seed)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE_MODEL, num_labels=len(LABELS), id2label=I2L, label2id=L2I)
    out_dir = f"{OUT_DIR}/seed{seed}"
    args = TrainingArguments(
        output_dir=out_dir, num_train_epochs=EPOCHS, per_device_train_batch_size=32,
        per_device_eval_batch_size=64, learning_rate=LR, warmup_steps=30, weight_decay=0.01,
        eval_strategy=("no" if FULL_TRAIN else "epoch"), save_strategy=("no" if FULL_TRAIN else "epoch"),
        load_best_model_at_end=(not FULL_TRAIN),
        metric_for_best_model=("eval_macro_f1" if os.environ.get("BEST_METRIC", "loss") == "f1" else "eval_loss"),
        greater_is_better=(os.environ.get("BEST_METRIC", "loss") == "f1"),   # v13: default = v9 (eval_loss)
        save_total_limit=1, logging_steps=20, report_to="none",
        fp16=torch.cuda.is_available(), seed=seed)
    if FULL_TRAIN:   # v14: use the validation rows for training too (holdout is never touched)
        print(f"FULL_TRAIN=1: training on train+val = {len(train_df) + len(val_df)} rows, {EPOCHS} fixed epochs, no early stopping")
    trainer = WTrainer(model=model, args=args,
                       train_dataset=to_ds(pd.concat([train_df, val_df], ignore_index=True) if FULL_TRAIN else train_df),
                       eval_dataset=None if FULL_TRAIN else to_ds(val_df),
                       data_collator=DataCollatorWithPadding(tok), compute_metrics=metrics,
                       callbacks=[] if FULL_TRAIN else [EarlyStoppingCallback(early_stopping_patience=PATIENCE)])
    trainer.train()
    trainer.save_model(out_dir)
    tok.save_pretrained(out_dir)

    # v11: threshold / class-bias tuning removed (raw argmax + seed ensemble is used instead)

    # holdout, evaluated once
    probs = softmax(trainer.predict(to_ds(test_df)).predictions)
    raw = probs.argmax(1)
    np.save(f"probs_seed{seed}.npy", probs)          # v11: needed for the ensemble below
    if len(set(raw.tolist())) <= 2:   # v12: collapse guard
        print(f"!!! WARNING seed={seed}: model predicts only {sorted(set(I2L[int(p)] for p in raw))} -> TRAINING COLLAPSED, "
              f"do not trust this run (try lower LR, or a different BASE_MODEL).")
    r_raw = report(f"DISTILBERT seed={seed} RAW", test_df, raw)
    print("   bootstrap (by pair_id), RAW:", pair_bootstrap_ci(test_df, raw))

    # v10: per-seed full-probability dump + breakdowns (variant / subtype), so errors can be inspected for EVERY seed
    full_s = test_df.assign(pred=[I2L[int(p)] for p in raw],
                            **{f"p_{l}": probs[:, i] for i, l in enumerate(LABELS)}).drop(columns=["quiz_context"])
    full_s["correct"] = (raw == test_df["label"].values)
    full_s.to_csv(f"distilbert_v2_holdout_preds_seed{seed}.csv", index=False)
    for col in ("variant", "subtype"):
        if col in full_s.columns:
            print(f"   RAW acc by {col}:")
            print(full_s.groupby(col)["correct"].agg(["size", "mean"]).round(3).sort_values("mean").to_string())

    if seed == ARGS.seeds[0]:
        print()
        print(classification_report(test_df["label"], raw, target_names=LABELS, digits=3, zero_division=0))
        print("Confusion matrix (rows=true, cols=pred):", LABELS)
        print(confusion_matrix(test_df["label"], raw))
        # error analysis: the costly mistakes
        full = test_df.assign(pred=[I2L[int(p)] for p in raw], p_cheat=probs[:, CHEAT]).drop(columns=["quiz_context"])
        full.to_csv("distilbert_v2_holdout_preds.csv", index=False)
        false_flags = full[(full["label"] == L2I["learning"]) & (full["pred"] == "cheating")]
        missed = full[(full["label"] == CHEAT) & (full["pred"] == "learning")]
        false_flags.to_csv("errors_learning_as_cheating.csv", index=False)
        missed.to_csv("errors_cheating_as_learning.csv", index=False)
        print(f"\nfalse flags (learning->cheating): {len(false_flags)} | by variant:")
        print(false_flags["variant"].value_counts().to_string())
        print(f"missed cheating (cheating->learning): {len(missed)}")
    return r_raw


results = [run_seed(s) for s in ARGS.seeds]


def summarize(tag, rs):
    print(f"\n--- {tag}: mean +/- std over seeds {ARGS.seeds} ---")
    summ = {}
    for k in sorted({k for r in rs for k in r}):
        vals = [r[k] for r in rs if k in r]
        summ[k] = {"mean": float(np.mean(vals)), "std": float(np.std(vals))}
        print(f"   {k:24s} {np.mean(vals):.3f} +/- {np.std(vals):.3f}")
    return summ


summ_raw = summarize("DistilBERT RAW (single seeds)", results)
print("\nReference (single deterministic run) Baseline B:",
      {k: round(v, 3) for k, v in res_b.items() if k in ("accuracy", "macro_f1", "flip_score", "cheat_precision", "learning_recall")})

# ---------- v11: ENSEMBLE = average the class probabilities of all seeds, then argmax ----------
P_ens = np.mean([np.load(f"probs_seed{s_}.npy") for s_ in ARGS.seeds], axis=0)
ens = P_ens.argmax(1)
r_ens = report(f"DISTILBERT ENSEMBLE (seeds {ARGS.seeds})", test_df, ens)
print(classification_report(test_df["label"], ens, target_names=LABELS, digits=3, zero_division=0))
print("ENSEMBLE confusion matrix (rows=true, cols=pred):", LABELS)
print(confusion_matrix(test_df["label"], ens))
_merge = lambda a_: np.where(np.asarray(a_) == L2I["ambiguous"], L2I["learning"], np.asarray(a_))
r_ens["acc_ambiguous_merged_with_learning"] = float(accuracy_score(_merge(test_df["label"].values), _merge(ens)))
print(f"ENSEMBLE accuracy if ambiguous+learning are one class: {r_ens['acc_ambiguous_merged_with_learning']:.3f}")
print("ENSEMBLE bootstrap (by pair_id):", pair_bootstrap_ci(test_df, ens))
test_df.assign(pred=[I2L[int(p)] for p in ens],
               **{f"p_{l}": P_ens[:, i] for i, l in enumerate(LABELS)}).drop(columns=["quiz_context"]) \
       .to_csv("distilbert_ensemble_holdout_preds.csv", index=False)

with open("distilbert_v2_metrics.json", "w") as f:
    json.dump({"baseline_prompt_only": res_a, "baseline_quiz_features": res_b,
               "distilbert_raw": summ_raw, "distilbert_ensemble": r_ens,
               "per_seed_raw": results}, f, indent=2)