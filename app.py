import aws_cdk as cdk

from cdk.stacks.data_pipeline import DataPipelineStack
from cdk.stacks.invoicing import InvoicingStack

app = cdk.App()
DataPipelineStack(app, "AutoBeanDataPipeline")
InvoicingStack(app, "AutoBeanInvoicing")
app.synth()
