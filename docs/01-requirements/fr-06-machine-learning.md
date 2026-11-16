# Machine Learning — `FR-ML`

Covers the full data science workflow on tabular data: preprocessing, feature engineering, training
of classical models and neural networks, experiment tracking, model registry and batch prediction.
Every step is available as a graphical step that generates editable Python (`FR-CODE`), inside a
notebook (`FR-NB-026`) or in the guided experiment screen (`FR-ML-001`).

## Experiments

| ID | Requirement | Release |
|---|---|---|
| FR-ML-001 | An editor can create an experiment from a dataset through a guided screen: choose the task (regression, binary or multi-class classification, clustering), the target column and the features. | R1 |
| FR-ML-002 | The guided screen produces a notebook made of graphical cells, which the editor can open and modify. The guided screen and the notebook are two views of the same pipeline. | R1 |
| FR-ML-003 | On choosing the target, the system reports data problems: target leakage suspects, constant or near-unique columns, class imbalance, high share of missing values. | R1 |

## Preprocessing and feature engineering

Each line is one or more graphical step types. All fitted steps (those that learn values from data,
such as a mean or a category list) are fitted on the training split only and saved in the model's
pipeline (`FR-ML-047`).

| ID | Requirement | Release |
|---|---|---|
| FR-ML-010 | **Split:** train / validation / test by ratio; random, stratified, by group, or by time order; fixed random seed. K-fold cross-validation. | R1 |
| FR-ML-011 | **Missing values:** drop rows or columns over a threshold; impute by constant, mean, median, most frequent, or nearest neighbours; add an "is missing" indicator. | R1 |
| FR-ML-012 | **Outliers:** detect by interquartile range, z-score or isolation forest; remove, clip or flag. | R1 |
| FR-ML-013 | **Encoding:** one-hot, ordinal, target, frequency; rare categories grouped; unknown categories handled at prediction time. | R1 |
| FR-ML-014 | **Scaling:** standard, min-max, robust, log, power transform. | R1 |
| FR-ML-015 | **Numeric features:** binning (equal width, quantile, custom), polynomial and interaction terms, arithmetic between columns. | R1 |
| FR-ML-016 | **Date features:** year, month, day, weekday, hour, is-weekend, elapsed time since a reference, cyclical encoding. | R1 |
| FR-ML-017 | **Text features:** length, word count, pattern presence, bag-of-words and TF-IDF with vocabulary limit. | R1 |
| FR-ML-018 | **Aggregated features:** statistics of a column per group, lag and rolling-window features on ordered data. | R1 |
| FR-ML-019 | **Feature selection:** by variance, correlation with the target, mutual information, model-based importance, or recursive elimination. | R1 |
| FR-ML-020 | **Dimensionality reduction:** principal component analysis, with explained-variance chart. | R1 |
| FR-ML-021 | **Class imbalance:** class weights, random over- and under-sampling, applied to the training split only. | R1 |
| FR-ML-022 | **Custom transformer:** a Python code step that follows the fit/transform interface and is saved in the pipeline. | R1 |
| FR-ML-023 | Each preprocessing step shows a before/after comparison of the affected columns on a sample. | R1 |
| FR-ML-024 | Embeddings of text columns with a pre-trained model stored in the deployment. | R2 |

## Models

| ID | Requirement | Release |
|---|---|---|
| FR-ML-030 | **Classical models**, each with a form for its main hyperparameters: linear and logistic regression (with regularisation), decision tree, random forest, gradient boosting, k-nearest neighbours, support vector machine, naive Bayes; k-means, DBSCAN and hierarchical clustering. | R1 |
| FR-ML-031 | **Neural network (fully connected)** configured by form: number of layers; per layer, the units, activation, dropout and batch normalisation; embedding layers for categorical features. | R1 |
| FR-ML-032 | Neural network training settings by form: loss, optimiser, learning rate and schedule, batch size, epochs, weight decay, early stopping (monitored metric, patience), random seed. | R1 |
| FR-ML-033 | The neural network form shows the resulting architecture as a diagram with the number of parameters per layer. | R1 |
| FR-ML-034 | The generated code for neural networks is plain PyTorch that the editor can modify freely (`FR-CODE-005`, `FR-CODE-006`). | R1 |
| FR-ML-035 | **Custom model:** any model written in Python in a code cell can be trained, tracked and registered like a form-configured one, provided it uses the DataLab client library's logging functions. | R1 |
| FR-ML-036 | Hyperparameter search: grid and random search over ranges set in the form, each trial recorded as a run. | R1 |
| FR-ML-037 | Automated search over model types and hyperparameters with a time budget; Bayesian optimisation. | R2 |
| FR-ML-038 | Graphical configuration of convolutional, recurrent and transformer networks for images, text, audio and time series. | R2 |

## Training

| ID | Requirement | Release |
|---|---|---|
| FR-ML-040 | Training runs either in the notebook kernel (interactive) or as a training job in the background, chosen by the editor. | R1 |
| FR-ML-041 | A training job continues when the user closes the browser, and survives a restart of the application server. | R1 |
| FR-ML-042 | During training, the interface shows live curves of loss and metrics per epoch for training and validation, elapsed time and estimated time remaining. | R1 |
| FR-ML-043 | A training job can be stopped by its owner or a workspace administrator; the best checkpoint so far is kept. | R1 |
| FR-ML-044 | Neural network training saves checkpoints and can resume from the last one after an interruption. | R1 |
| FR-ML-045 | A training job uses a GPU when one is available and allowed (`FR-NB-049`); otherwise it runs on CPU with a visible notice. | R1 |
| FR-ML-046 | Training jobs wait in a queue when resources are busy; the user sees their position. Workspace administrators set per-workspace limits on concurrent jobs, memory, GPU and duration. | R1 |
| FR-ML-047 | The saved model includes its whole pipeline (preprocessing and feature engineering steps, fitted), so prediction on raw data reproduces training-time transformations exactly. | R1 |
| FR-ML-048 | Distributed training across several GPUs or machines. | R2 |

## Tracking and evaluation

| ID | Requirement | Release |
|---|---|---|
| FR-ML-060 | Each run records: parameters, metrics (final and per step), the pipeline code, the dataset and its extract version (`FR-PREP-067`), the environment (package versions), the random seed, the author, start time and duration, and status. | R1 |
| FR-ML-061 | A run can be reproduced: "re-run" recreates it from its recorded code, data version and environment. | R1 |
| FR-ML-062 | The experiment page lists runs in a table that can be sorted and filtered by any parameter or metric. | R1 |
| FR-ML-063 | Several runs can be compared side by side: parameter differences, metric table, overlaid learning curves. | R1 |
| FR-ML-064 | Evaluation for classification: accuracy, precision, recall, F1, ROC curve and AUC, precision-recall curve, confusion matrix, adjustable decision threshold. | R1 |
| FR-ML-065 | Evaluation for regression: MAE, RMSE, R², residual plot, predicted-versus-actual plot. | R1 |
| FR-ML-066 | Evaluation for clustering: silhouette score, cluster sizes, cluster profile per feature, two-dimensional projection. | R1 |
| FR-ML-067 | Evaluation metrics are computed on the test split, which is never used for training or hyperparameter selection. | R1 |
| FR-ML-068 | Explanation: global feature importance (permutation), partial dependence per feature, and contribution of each feature for a single prediction. | R1 |
| FR-ML-069 | Metrics can be broken down by the values of a chosen column, to check performance per group. | R1 |
| FR-ML-070 | Runs can log custom artefacts (files, charts) viewable on the run page. | R1 |

## Registry and prediction

| ID | Requirement | Release |
|---|---|---|
| FR-ML-080 | An editor can register a run's model under a name; each registration creates a new version. | R1 |
| FR-ML-081 | Each model version has a stage (none, staging, production, archived), a description, and a link to its run. Stage changes are audited. | R1 |
| FR-ML-082 | A model version records its input schema (expected columns and types) and output schema. | R1 |
| FR-ML-083 | Batch prediction: apply a model version to a dataset whose columns match the input schema, producing a dataset with the predictions (and class probabilities) added. | R1 |
| FR-ML-084 | Batch prediction can be scheduled (`FR-WS-060`) and chained after the refresh of its input dataset. | R1 |
| FR-ML-085 | A registered model can be exported as a file (native format, and ONNX where the model type allows) with its pipeline. | R1 |
| FR-ML-086 | A model file trained outside DataLab can be imported into the registry with a declared schema. | R1 |
| FR-ML-087 | Model files are loaded only inside the isolated execution environment, never in the application server. | R1 |
| FR-ML-088 | A registered model can be called in a measure or calculated column as a function. | R2 |
| FR-ML-089 | Real-time serving of a model version through an authenticated API endpoint. | R2 |
| FR-ML-090 | Monitoring of prediction drift: comparison of the distribution of input features and predictions against the training data, with alerts. | R2 |
| FR-ML-091 | Feature store: reusable feature definitions shared across experiments. | R2 |
