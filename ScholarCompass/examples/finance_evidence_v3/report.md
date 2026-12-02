# ScholarCompass 调研报告

问题：金融预测

状态：completed_needs_review；模式：local_llm；数据模式：frozen_selection_evidence_refresh

> 当前证据来自摘要或元数据，未精读全文。引文存在不代表支持关系已获人工确认。

## 调研概述

金融预测领域研究涵盖混合模型、机器学习算法和计量经济模型的应用。

## 混合模型在金融预测中的应用

ARIMA-CNN-SVM混合模型和深度学习与计量模型的结合被提出以提高金融预测的准确性，通过捕捉非线性和线性模式提升预测效果。

依据：Pe68ad2143d9c, Pd0aa7eabbed2

## 机器学习与计量经济模型的比较

研究比较了机器学习算法（如线性回归、K近邻、支持向量机、LSTM）和计量经济模型（如ARIMA、CAPM、Fama-French因子模型）在股票市场预测中的表现。

依据：Pc6975ab48c66

## 建议阅读顺序

以下按本轮相关性筛选顺序排列，不代表论文质量或学术影响力排名。

1. Time Series Analysis: Hybrid Econometric - Machine Learning Model for Improved Financial Forecasting（Pe68ad2143d9c）：研究提出混合模型用于金融预测，符合金融预测研究问题
2. A Comparative Analysis of the Application of Machine Learning Algorithms and Econometric Models in Stock Market Prediction（Pc6975ab48c66）：论文比较了机器学习算法和计量模型在股票市场预测中的应用，符合金融预测研究问题
3. Hybrid Deep Learning and Econometric Models for Financial Market Forecasting: A Review of Emerging Approaches and Their Impact on Trend Prediction（Pd0aa7eabbed2）：论文讨论了深度学习与计量模型的混合方法在金融市场预测中的应用，符合金融预测研究问题

## 1. Time Series Analysis: Hybrid Econometric - Machine Learning Model for Improved Financial Forecasting

ID：Pe68ad2143d9c；年份：2025；来源：openalex
链接：https://jcbi.org/index.php/Main/article/view/1028

证据层级：abstract
核查：model_supported_needs_human_review

- 提出ARIMA-CNN-SVM混合模型用于金融预测。
  - 原文：Financial forecasting in stock markets is a complex problem due to inherent volatility and non-linearity. This research proposes a hybrid Auto-Regressive Integrated Moving Average (ARIMA) - Convolutional Neural Network (CNN) - Support Vector Machine (SVM) model to enhance the accuracy of time-series predictions. The hybrid model integrates ARIMA for capturing linear trends, CNN for extracting non-linear features, and SVM for the final classification of trend directions.
  - 证据ID：Pe68ad2143d9c:S1
- 混合模型在预测准确率上优于单独的ARIMA和CNN模型。
  - 原文：The study is conducted on an 8-year stock market dataset (2015-2023) from Euronext, with 21 features and 1787 observations. The Mean Squared Error (MSE), Root Mean Squared Error (RMSE), and F1-score are used to evaluate performance. Results indicate that the hybrid model achieves a prediction accuracy of 59%, outperforming standalone ARIMA (48%) and CNN (54%). Comparative analysis with ARIMA-LSTM and ARIMA-RNN further validates the robustness of the proposed approach.
  - 证据ID：Pe68ad2143d9c:S2
- 使用MSE、RMSE和F1-score评估模型性能。
  - 原文：The study is conducted on an 8-year stock market dataset (2015-2023) from Euronext, with 21 features and 1787 observations. The Mean Squared Error (MSE), Root Mean Squared Error (RMSE), and F1-score are used to evaluate performance. Results indicate that the hybrid model achieves a prediction accuracy of 59%, outperforming standalone ARIMA (48%) and CNN (54%). Comparative analysis with ARIMA-LSTM and ARIMA-RNN further validates the robustness of the proposed approach.
  - 证据ID：Pe68ad2143d9c:S2
- 局限/待确认：not available in abstract

## 2. A Comparative Analysis of the Application of Machine Learning Algorithms and Econometric Models in Stock Market Prediction

ID：Pc6975ab48c66；年份：2022；来源：openalex
链接：https://doi.org/10.54691/bcpbm.v34i.3108

证据层级：abstract
核查：model_supported_needs_human_review

- 该研究比较了机器学习算法和计量经济模型在股票市场预测中的应用。
  - 原文：This paper provides a comprehensive review of the application and comparison of Machine Learning (ML) algorithms and Econometric Models in stock market prediction. The mentioned models are categorized into (i) ML algorithms, including Linear Regression (LR), K-nearest neighbors (KNN), Support Vector Machine (SVM), and Long Short-Term Memory (LSTM).
  - 证据ID：Pc6975ab48c66:S2
- 研究涵盖了包括线性回归、K近邻、支持向量机和长短期记忆网络在内的机器学习算法。
  - 原文：This paper provides a comprehensive review of the application and comparison of Machine Learning (ML) algorithms and Econometric Models in stock market prediction. The mentioned models are categorized into (i) ML algorithms, including Linear Regression (LR), K-nearest neighbors (KNN), Support Vector Machine (SVM), and Long Short-Term Memory (LSTM).
  - 证据ID：Pc6975ab48c66:S2
- 研究还涉及了自回归积分移动平均模型、资本资产定价模型和法玛-弗伦奇因子模型等计量经济模型。
  - 原文：(ii) Econometric Models, including Autoregressive Integrated Moving Average (ARIMA) Model, Capital Asset Pricing Model (CAPM), and Fama-French (FF) Factor Model.
  - 证据ID：Pc6975ab48c66:S3
- 局限/待确认：not available in abstract

## 3. Hybrid Deep Learning and Econometric Models for Financial Market Forecasting: A Review of Emerging Approaches and Their Impact on Trend Prediction

ID：Pd0aa7eabbed2；年份：2025；来源：crossref, openalex
链接：https://doi.org/10.64388/irev9i4-1711244-6550

证据层级：abstract
核查：model_supported_needs_human_review

- 混合深度学习与计量模型的方法被提出以提高金融市场的预测能力。
  - 原文：Financial markets forecasting has been a challenge since it is difficult, due to nonlinearity and dynamism of financial data. Traditional econometric frameworks like ARIMA and GARCH are often widely used and regularly fail to capture complicated trends. Combination of deep learning technology with the econometric models which brings about hybrid models have also emerged as an effective approach to enhance forecast accuracy and strength.
  - 证据ID：Pd0aa7eabbed2:S1
- 混合模型能够同时捕捉非线性和线性模式，从而显著提升预测效果。
  - 原文：This literature review provides a very comprehensive analysis of the hybrid deep learning and econometric models to predict in the financial markets. We refer to various hybrid approaches that can be used, their applications, benefits, and challenges through this far-ranging study of recent studies. The findings prove that hybrid models can significantly improve predictive power because they can find both nonlinear and linear patterns.
  - 证据ID：Pd0aa7eabbed2:S2
- 局限/待确认：not available in abstract

## 检索边界

- 未覆盖子题：
- 失败来源：
- 候选集及词法覆盖不代表领域全集；无结果不意味着不存在相关论文。
